"""
Interactive demo of the Expense Compliance System. Uses the same
app/service.py logic as the FastAPI backend and pytest suite.

Run locally:    streamlit run streamlit_app.py
"""
import time
import os
import glob
import threading
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from passlib.context import CryptContext

from app.database import Base
from app.models import User, Budget, Expense, Role, ExpenseStatus, AuditLog, ExpenseApproval, BillImage
from app.service import create_expense, approve_expense, reject_expense, ServiceError
from app.bill_extraction import extract_bill, parse_bill_fields
from app.bill_storage import persist_uploaded_bill, record_bill_image, validate_upload

SAMPLE_BILLS_DIR = os.path.join(os.path.dirname(__file__), "assets", "sample_bills")

st.set_page_config(page_title="Expense Compliance System — SDET Demo", layout="wide")
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Each browser session gets its own isolated in-memory DB.
DEMO_PASSWORD = "pass123"


def fresh_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # keeps the in-memory DB alive across Streamlit reruns
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add_all([
        Budget(department_id="ENG_DEPT", remaining_budget=5000.0),
        Budget(department_id="HR_DEPT", remaining_budget=10000.0),
    ])
    db.add_all([
        User(username="eng_employee", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.EMPLOYEE, department_id="ENG_DEPT"),
        User(username="eng_manager", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.MANAGER, department_id="ENG_DEPT"),
        User(username="eng_manager2", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.MANAGER, department_id="ENG_DEPT"),
        User(username="hr_employee", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.EMPLOYEE, department_id="HR_DEPT"),
        User(username="hr_manager", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.MANAGER, department_id="HR_DEPT"),
        User(username="hr_manager2", hashed_password=pwd_context.hash(DEMO_PASSWORD),
             role=Role.MANAGER, department_id="HR_DEPT"),
    ])
    db.commit()
    return db


if "db" not in st.session_state:
    st.session_state.db = fresh_engine()
if "current_user" not in st.session_state:
    st.session_state.current_user = None

db = st.session_state.db


def get_user(username):
    return db.query(User).filter(User.username == username).first()


def reset_demo():
    st.session_state.db = fresh_engine()
    st.session_state.current_user = None
    st.rerun()


# Sidebar: login + reset
st.sidebar.title("🔐 Demo Login")
st.sidebar.caption(f"All demo users share the password `{DEMO_PASSWORD}`")

usernames = ["eng_employee", "eng_manager", "eng_manager2", "hr_employee", "hr_manager", "hr_manager2"]
selected_user = st.sidebar.selectbox("Log in as", usernames)

if st.sidebar.button("Log in", use_container_width=True):
    st.session_state.current_user = selected_user
    st.rerun()

if st.session_state.current_user:
    user = get_user(st.session_state.current_user)
    st.sidebar.success(f"Logged in as **{user.username}**\n\nRole: {user.role.value}\n\nDept: {user.department_id}")

if st.sidebar.button("🔄 Reset all demo data", use_container_width=True):
    reset_demo()

st.sidebar.divider()
st.sidebar.caption(
    "This UI calls the exact same `app/service.py` functions used by the "
    "FastAPI backend and the pytest suite — nothing here is faked for the demo."
)

st.title("💼 Expense Compliance System")
st.caption("A backend built to demonstrate SDET-style testing: authz boundaries, race conditions, fuzzing, and rollback safety.")

if not st.session_state.current_user:
    st.info("👈 Log in with a demo user to get started.")
    st.stop()

user = get_user(st.session_state.current_user)

tab_dashboard, tab_submit, tab_bill, tab_approve, tab_audit, tab_attacks = st.tabs(
    ["📊 Dashboard", "📝 Submit Expense", "🧾 Upload Bill", "✅ Approve Expense", "📜 Audit Log", "🧨 Attack Demos"]
)

# --- Dashboard ---
with tab_dashboard:
    col1, col2 = st.columns(2)
    for col, dept in zip([col1, col2], ["ENG_DEPT", "HR_DEPT"]):
        budget = db.query(Budget).filter(Budget.department_id == dept).first()
        with col:
            st.metric(f"{dept} remaining budget", f"₹{budget.remaining_budget:,.2f}")

    st.subheader("All Expenses")
    expenses = db.query(Expense).order_by(Expense.id).all()
    if expenses:
        st.dataframe(
            [{"ID": e.id, "Department": e.department_id, "Amount": e.amount, "Status": e.status.value} for e in expenses],
            use_container_width=True,
        )
    else:
        st.caption("No expenses yet — submit one in the next tab.")

# --- Submit ---
with tab_submit:
    st.subheader(f"Submit an expense as {user.username} ({user.department_id})")
    st.caption("Note: you can only submit expenses under your own department — see the 'Department spoofing' attack demo for why.")
    with st.form("submit_form"):
        exp_id = st.text_input("Expense ID", value=f"EXP-{int(time.time()) % 100000}")
        dept = st.text_input("Department", value=user.department_id, disabled=True)
        amount = st.number_input("Amount (₹)", min_value=0.0, step=100.0, value=500.0)
        submitted = st.form_submit_button("Submit expense")

    if submitted:
        try:
            create_expense(db, exp_id, dept, amount, user.id, user.department_id)
            st.success(f"Expense {exp_id} submitted — status PENDING")
        except ServiceError as e:
            st.error(f"[{e.status_code}] {e.detail}")

# --- Upload Bill (OCR extraction) ---
with tab_bill:
    st.subheader("🧾 Upload a bill to auto-extract expense details")
    st.caption(
        "Runs real OCR (Tesseract) on the image, then parses merchant name, date, "
        "time, and total from the raw text. This is genuinely reading the pixels — "
        "nothing here is hardcoded to the sample images."
    )

    source = st.radio("Bill source", ["Choose a sample bill", "Upload my own"], horizontal=True)

    image_path_to_use = None
    uploaded_bytes = None

    if source == "Choose a sample bill":
        sample_paths = sorted(glob.glob(os.path.join(SAMPLE_BILLS_DIR, "*.png")))
        if not sample_paths:
            st.error("No sample bills found. Run `python scripts/generate_sample_bills.py` first.")
        else:
            labels = {os.path.basename(p): p for p in sample_paths}
            chosen_label = st.selectbox("Pick a sample bill", list(labels.keys()))
            image_path_to_use = labels[chosen_label]
            st.image(image_path_to_use, width=350, caption=chosen_label)
    else:
        uploaded_file = st.file_uploader("Upload a bill/receipt image", type=["png", "jpg", "jpeg"])
        if uploaded_file is not None:
            uploaded_bytes = uploaded_file.getvalue()
            try:
                # Validation happens at the save point, not just the UI filter above.
                image_path_to_use = persist_uploaded_bill(uploaded_bytes, uploaded_file.name)
                st.session_state.persisted_bill_path = image_path_to_use
                st.image(uploaded_bytes, width=350, caption="Uploaded bill (saved to permanent storage)")
            except ServiceError as e:
                st.error(f"[{e.status_code}] {e.detail}")
                image_path_to_use = None

    if image_path_to_use and st.button("🔍 Extract fields from this bill"):
        with st.spinner("Running OCR..."):
            result = extract_bill(image_path_to_use)
        st.session_state.last_bill_result = result
        st.session_state.last_bill_image_path = image_path_to_use

    if "last_bill_result" in st.session_state:
        result = st.session_state.last_bill_result
        st.divider()
        st.write("**Extracted fields:**")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Merchant", result.merchant_name or "—")
        c2.metric("Date", result.date_parsed or result.date_raw or "—")
        c3.metric("Time", result.time_raw or "—")
        c4.metric("Total", f"₹{result.total_amount:,.2f}" if result.total_amount is not None else "—")

        if result.warnings:
            for w in result.warnings:
                st.warning(f"⚠️ {w}")
        else:
            st.success("✅ All fields extracted cleanly, no validation warnings.")

        with st.expander("Show raw OCR text"):
            st.code(result.raw_text or "(empty)")

        if result.total_amount is not None:
            st.divider()
            st.write("**Use this to submit an expense:**")
            prefill_id = f"EXP-BILL-{int(time.time()) % 100000}"
            bill_exp_id = st.text_input("Expense ID", value=prefill_id, key="bill_exp_id")
            if st.button("📝 Submit as expense using extracted total"):
                try:
                    create_expense(db, bill_exp_id, user.department_id, result.total_amount, user.id, user.department_id)
                    # Retain the original bill image, linked to the uploader and expense.
                    record_bill_image(
                        db,
                        file_path=st.session_state.get("last_bill_image_path", "unknown"),
                        uploaded_by=user.id,
                        extracted_merchant=result.merchant_name,
                        extracted_total=result.total_amount,
                        expense_id=bill_exp_id,
                    )
                    st.success(
                        f"Expense {bill_exp_id} submitted for ₹{result.total_amount:,.2f} "
                        f"(merchant: {result.merchant_name or 'unknown'}) — status PENDING. "
                        f"Original bill image retained (see Audit Log tab)."
                    )
                except ServiceError as e:
                    st.error(f"[{e.status_code}] {e.detail}")


with tab_approve:
    st.subheader(f"Approve as {user.username} ({user.role.value}, {user.department_id})")
    actionable = (
        db.query(Expense)
        .filter(Expense.status.in_([ExpenseStatus.PENDING, ExpenseStatus.PARTIALLY_APPROVED]))
        .all()
    )

    if not actionable:
        st.caption("No expenses awaiting action.")
    else:
        def label_for(e):
            submitter = db.query(User).filter(User.id == e.submitted_by).first()
            submitter_name = submitter.username if submitter else "unknown"
            approvals_so_far = db.query(ExpenseApproval).filter(ExpenseApproval.expense_id == e.id).count()
            return (
                f"{e.id}  |  ₹{e.amount:,.2f}  |  {e.department_id}  |  submitted by {submitter_name}  "
                f"|  {approvals_so_far}/{e.required_approvals} approvals"
            )

        options = {label_for(e): e for e in actionable}
        chosen_label = st.selectbox("Expense awaiting action", list(options.keys()))
        chosen_expense = options[chosen_label]

        submitter = db.query(User).filter(User.id == chosen_expense.submitted_by).first()
        dept_matches = chosen_expense.department_id == user.department_id
        approvers_so_far = (
            db.query(ExpenseApproval).filter(ExpenseApproval.expense_id == chosen_expense.id).all()
        )
        already_approved_by_me = any(a.approver_id == user.id for a in approvers_so_far)

        with st.container(border=True):
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Amount", f"₹{chosen_expense.amount:,.2f}")
            c2.metric("Department", chosen_expense.department_id)
            c3.metric("Submitted by", submitter.username if submitter else "unknown")
            c4.metric("Approvals", f"{len(approvers_so_far)}/{chosen_expense.required_approvals}")

            if chosen_expense.required_approvals > 1:
                st.caption(
                    f"⚠️ This expense is ₹{chosen_expense.amount:,.2f}, at or above the "
                    f"multi-level approval threshold - it needs {chosen_expense.required_approvals} "
                    f"DISTINCT managers to approve before funds move."
                )
            if not dept_matches:
                st.warning(
                    f"⚠️ This expense belongs to **{chosen_expense.department_id}**, but you're "
                    f"a manager for **{user.department_id}**. Action will be blocked (IDOR protection)."
                )
            if already_approved_by_me:
                st.info("You've already approved this expense - you can't approve it again, but another manager still can.")

        col_approve, col_reject = st.columns(2)
        with col_approve:
            if st.button("✅ Approve this expense", disabled=already_approved_by_me):
                try:
                    result = approve_expense(db, chosen_expense.id, user.id, user.role.value, user.department_id)
                    if result.status == ExpenseStatus.PARTIALLY_APPROVED:
                        st.success(f"{result.id}: approval recorded. Still needs at least one more distinct manager.")
                    else:
                        st.success(f"{result.id} fully approved. Funds deducted.")
                except ServiceError as e:
                    st.error(f"[{e.status_code}] {e.detail}")

        with col_reject:
            reject_reason = st.text_input("Rejection reason (optional)", key="reject_reason")
            if st.button("❌ Reject this expense"):
                try:
                    result = reject_expense(db, chosen_expense.id, user.id, user.role.value, user.department_id,
                                             reason=reject_reason or None)
                    st.success(f"{result.id} rejected.")
                except ServiceError as e:
                    st.error(f"[{e.status_code}] {e.detail}")

# --- Audit Log ---
with tab_audit:
    st.subheader("📜 Audit Log")
    st.caption(
        "Every approval, rejection, and creation attempt is logged here — "
        "including BLOCKED attempts. Try an attack in the 'Attack Demos' tab, "
        "then come back here: the attempt leaves a permanent record even "
        "though it was rejected."
    )

    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).all()
    if not logs:
        st.caption("No audit events yet.")
    else:
        st.dataframe(
            [
                {
                    "Time": log.created_at,
                    "Actor": log.actor_username,
                    "Action": log.action,
                    "Target": log.target_expense_id,
                    "Outcome": "✅ SUCCESS" if log.outcome == "SUCCESS" else "🚫 BLOCKED",
                    "Detail": log.detail,
                }
                for log in logs
            ],
            use_container_width=True,
        )

    st.divider()
    st.subheader("🧾 Retained Bill Images")
    st.caption("Original receipt images are kept on file, linked to who uploaded them — not discarded after extraction.")
    bills = db.query(BillImage).order_by(BillImage.id.desc()).all()
    if not bills:
        st.caption("No bills uploaded yet.")
    else:
        for b in bills:
            uploader = db.query(User).filter(User.id == b.uploaded_by).first()
            st.write(
                f"**{b.extracted_merchant or 'Unknown merchant'}** — ₹{b.extracted_total or 0:,.2f} "
                f"— uploaded by `{uploader.username if uploader else 'unknown'}`"
                + (f" — linked to expense `{b.expense_id}`" if b.expense_id else " (not yet linked to an expense)")
            )


# --- Attack demos ---
with tab_attacks:
    st.subheader("🧨 Try to break it")
    demo = st.radio(
        "Pick a scenario",
        ["IDOR attack", "Department spoofing", "Race condition (dual approval)", "Input fuzzing", "Chaos / rollback"],
        horizontal=True,
    )

    st.divider()

    if demo == "IDOR attack":
        st.markdown(
            "**Scenario:** log in as `hr_manager`, then try to approve an expense that "
            "belongs to `ENG_DEPT`. It should be blocked with a 403, regardless of what "
            "expense ID you guess."
        )
        target_id = st.text_input("Expense ID to attack (must belong to another department)", value="EXP-9921")
        if st.button("Attempt unauthorized approval"):
            try:
                approve_expense(db, target_id, user.id, user.role.value, user.department_id)
                st.error("⚠️ This should not have succeeded — check the logic!")
            except ServiceError as e:
                if e.status_code == 403:
                    st.success(f"✅ Correctly blocked: [{e.status_code}] {e.detail}")
                else:
                    st.warning(f"[{e.status_code}] {e.detail}")

    elif demo == "Department spoofing":
        st.markdown(
            "**Scenario:** the *submission* endpoint, not the approval endpoint, is under "
            "attack here. Log in as an `hr_employee` and try to create an expense claiming "
            "`department_id=\"ENG_DEPT\"` — i.e. lying about which budget it should draw from. "
            "This bypasses the UI's locked department field by calling the backend directly, "
            "the same way an attacker could via `curl` or Postman."
        )
        spoof_dept = st.selectbox(
            "Department to spoof (should differ from your own)",
            [d for d in ["ENG_DEPT", "HR_DEPT"] if d != user.department_id],
        )
        if st.button("Attempt to submit expense under a spoofed department"):
            try:
                create_expense(
                    db, f"EXP-SPOOF-{int(time.time())}", spoof_dept, 500,
                    user.id, user.department_id,  # real department passed to the service, spoof_dept is the attack payload
                )
                st.error("⚠️ This should not have succeeded — department spoofing bug!")
            except ServiceError as e:
                st.success(f"✅ Correctly blocked: [{e.status_code}] {e.detail}")

    elif demo == "Race condition (dual approval)":
        st.markdown(
            "**Scenario:** ENG_DEPT has ₹5,000. Two ₹4,000 expenses (₹8,000 total) are "
            "fired at the *same instant*. Only one should succeed; final budget should "
            "land at exactly **₹1,000** — never negative, never double-approved."
        )
        if st.button("🔥 Fire both approvals simultaneously"):
            eng_manager = get_user("eng_manager")
            budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
            budget.remaining_budget = 5000.0
            db.commit()

            for old in db.query(Expense).filter(Expense.id.in_(["EXP-RACE-A", "EXP-RACE-B"])).all():
                db.delete(old)
            db.commit()
            create_expense(db, "EXP-RACE-A", "ENG_DEPT", 4000, eng_manager.id, "ENG_DEPT")
            create_expense(db, "EXP-RACE-B", "ENG_DEPT", 4000, eng_manager.id, "ENG_DEPT")

            results = {}

            def attempt(exp_id):
                try:
                    approve_expense(db, exp_id, eng_manager.id, eng_manager.role.value, eng_manager.department_id)
                    results[exp_id] = "✅ APPROVED"
                except ServiceError as e:
                    results[exp_id] = f"❌ REJECTED [{e.status_code}] {e.detail}"

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(attempt, "EXP-RACE-A")
                f2 = pool.submit(attempt, "EXP-RACE-B")
                f1.result()
                f2.result()

            for exp_id, outcome in results.items():
                st.write(f"**{exp_id}**: {outcome}")

            final_budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
            st.metric("Final ENG_DEPT budget", f"₹{final_budget.remaining_budget:,.2f}")
            if final_budget.remaining_budget == 1000.0:
                st.success("✅ Exactly ₹1,000 remaining — no double-spend occurred.")
            else:
                st.error("⚠️ Budget is wrong — race condition protection failed!")

    elif demo == "Input fuzzing":
        st.markdown(
            "**Scenario:** try to submit malformed or malicious input directly. "
            "It should always be rejected cleanly."
        )
        colA, colB = st.columns(2)
        with colA:
            if st.button("Try negative amount (-1000)"):
                try:
                    create_expense(db, f"EXP-FUZZ-{int(time.time())}", user.department_id, -1000, user.id, user.department_id)
                    st.error("⚠️ Negative amount was accepted — bug!")
                except ServiceError as e:
                    st.success(f"✅ Correctly rejected: [{e.status_code}] {e.detail}")
        with colB:
            if st.button("Try SQL injection in ID"):
                try:
                    create_expense(db, "100; DROP TABLE Budgets;", user.department_id, 500, user.id, user.department_id)
                    st.warning("Accepted as a plain string ID (safe, since queries are parameterized) — but check the Dashboard tab to confirm Budgets table is untouched.")
                except ServiceError as e:
                    st.success(f"✅ Rejected: [{e.status_code}] {e.detail}")

        custom_amount = st.text_input("Or type your own amount to test (e.g. 'abc', -5, 0)", value="")
        if st.button("Submit custom test payload") and custom_amount != "":
            try:
                amt = float(custom_amount)
                create_expense(db, f"EXP-CUSTOM-{int(time.time())}", user.department_id, amt, user.id, user.department_id)
                st.success("Accepted — valid positive number.")
            except (ValueError, ServiceError) as e:
                detail = e.detail if isinstance(e, ServiceError) else "not a valid number"
                st.success(f"✅ Correctly rejected: {detail}")

    elif demo == "Chaos / rollback":
        st.markdown(
            "**Scenario:** an approval is a two-part operation — (1) deduct from the "
            "budget, (2) mark the expense APPROVED. What happens if the system crashes "
            "*between* those two steps — say, a database timeout right after step 1? "
            "A naive system would leave the budget silently reduced with the expense "
            "still stuck PENDING forever — money vanishes with no record of why. "
            "This system wraps both steps in **one atomic transaction**, so a failure "
            "at any point undoes everything, as if nothing happened."
        )

        eng_manager = get_user("eng_manager")
        exp_id = "EXP-CHAOS-DEMO"

        colA, colB = st.columns(2)
        with colA:
            if st.button("① Set up a fresh ₹1,000 pending expense"):
                for old in db.query(Expense).filter(Expense.id == exp_id).all():
                    db.delete(old)
                db.commit()
                create_expense(db, exp_id, "ENG_DEPT", 1000, eng_manager.id, "ENG_DEPT")
                st.success(f"{exp_id} created — PENDING, ₹1,000")

        with colB:
            if st.button("🔄 Reset just this demo's budget to ₹5,000"):
                budget = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()
                budget.remaining_budget = 5000.0
                db.commit()
                st.success("ENG_DEPT budget reset to ₹5,000")

        st.divider()

        # Snapshot before the risky operation
        exp_before = db.query(Expense).filter(Expense.id == exp_id).first()
        budget_before = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()

        if exp_before is None:
            st.info("Click step ① above first to create the demo expense.")
        else:
            st.write("**State before approval attempt:**")
            c1, c2 = st.columns(2)
            c1.metric("Expense status", exp_before.status.value)
            c2.metric("ENG_DEPT budget", f"₹{budget_before.remaining_budget:,.2f}")

            st.write("")
            if st.button("💥 ② Approve, but inject a failure mid-transaction"):
                status_box = st.status("Running the approval transaction...", expanded=True)
                status_box.write("Step 1: Checking manager role and department — OK")
                status_box.write("Step 2: Deducting ₹1,000 from ENG_DEPT budget (atomic UPDATE)...")

                def boom():
                    status_box.write("💥 Step 3: **Simulated DB timeout / network drop happens here** — before the expense status is committed as APPROVED.")
                    raise ConnectionError("Simulated DB timeout")

                try:
                    approve_expense(
                        db, exp_id, eng_manager.id, eng_manager.role.value, eng_manager.department_id,
                        fault_injector=boom,
                    )
                    status_box.update(label="⚠️ Unexpected success — this should have failed!", state="error")
                except ServiceError as e:
                    status_box.write(f"Step 4: Exception caught → entire transaction rolled back (both the budget deduction AND the status change are undone)")
                    status_box.update(label=f"Transaction rolled back: [{e.status_code}] {e.detail}", state="complete")

                    exp_after = db.query(Expense).filter(Expense.id == exp_id).first()
                    budget_after = db.query(Budget).filter(Budget.department_id == "ENG_DEPT").first()

                    st.write("**State after the failure — compare to before:**")
                    c1, c2 = st.columns(2)
                    c1.metric("Expense status", exp_after.status.value,
                              delta="unchanged ✅" if exp_after.status == exp_before.status else "CHANGED ⚠️")
                    c2.metric("ENG_DEPT budget", f"₹{budget_after.remaining_budget:,.2f}",
                              delta="unchanged ✅" if budget_after.remaining_budget == budget_before.remaining_budget else "CHANGED ⚠️")

                    if exp_after.status == exp_before.status and budget_after.remaining_budget == budget_before.remaining_budget:
                        st.success("✅ Nothing changed — the failed transaction left zero trace, exactly as it should.")
                    else:
                        st.error("⚠️ Something changed despite the failure — rollback isn't working correctly!")

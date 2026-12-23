import os
import re
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from mysql.connector import Error
from db import get_db_connection

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "lifelink-dev-secret-change-later")

BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]


def login_required(view):
    """Redirect unauthenticated users to the admin login page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "admin_id" not in session:
            flash("Please log in as an admin to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Public Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "admin_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT admin_id, username, password_hash, full_name FROM Admin WHERE username = %s",
                (username,),
            )
            admin = cursor.fetchone()

            # Supports Werkzeug hashes AND temporary plaintext sample rows during dev
            valid_password = False
            if admin:
                stored = admin["password_hash"]
                if stored.startswith(("scrypt:", "pbkdf2:")):
                    valid_password = check_password_hash(stored, password)
                else:
                    valid_password = (stored == password)

            if admin and valid_password:
                session["admin_id"] = admin["admin_id"]
                session["admin_name"] = admin.get("full_name") or admin["username"]
                flash(f"Welcome back, {session['admin_name']}!", "success")
                return redirect(url_for("dashboard"))

            flash("Invalid username or password.", "danger")
        except Error as err:
            flash(f"Database error during login: {err}", "danger")
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    stats = {
        "total_donors": 0,
        "total_units": 0,
        "pending_requests": 0,
        "approved_requests": 0,
    }
    recent_requests = []

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS cnt FROM Donors")
        stats["total_donors"] = cursor.fetchone()["cnt"]

        cursor.execute("SELECT COALESCE(SUM(available_units), 0) AS total FROM Blood_Inventory")
        stats["total_units"] = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM Blood_Requests WHERE status = 'Pending'")
        stats["pending_requests"] = cursor.fetchone()["cnt"]

        cursor.execute("SELECT COUNT(*) AS cnt FROM Blood_Requests WHERE status = 'Approved'")
        stats["approved_requests"] = cursor.fetchone()["cnt"]

        cursor.execute(
            """
            SELECT br.request_id, r.name AS recipient_name,
                   br.blood_group_requested, br.units_required,
                   br.request_date, br.status
            FROM Blood_Requests br
            JOIN Recipients r ON br.recipient_id = r.recipient_id
            ORDER BY br.request_date DESC, br.request_id DESC
            LIMIT 5
            """
        )
        recent_requests = cursor.fetchall()
    except Error as err:
        flash(f"Error loading dashboard: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return render_template("dashboard.html", stats=stats, recent_requests=recent_requests)


# ---------------------------------------------------------------------------
# Donors (Part 3)
# ---------------------------------------------------------------------------

@app.route("/donors")
@login_required
def donors():
    blood_group = request.args.get("blood_group", "").strip()
    search_q = request.args.get("q", "").strip()

    query = "SELECT * FROM Donors WHERE 1=1"
    params = []

    if blood_group in BLOOD_GROUPS:
        query += " AND blood_group = %s"
        params.append(blood_group)

    if search_q:
        query += " AND (name LIKE %s OR phone LIKE %s)"
        like = f"%{search_q}%"
        params.extend([like, like])

    query += " ORDER BY donor_id DESC"

    donor_list = []
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, tuple(params))
        donor_list = cursor.fetchall()
    except Error as err:
        flash(f"Error fetching donors: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return render_template(
        "donors.html",
        donors=donor_list,
        blood_groups=BLOOD_GROUPS,
        selected_group=blood_group,
        search_q=search_q,
    )


@app.route("/donors/add", methods=["POST"])
@login_required
def add_donor():
    name = request.form.get("name", "").strip()
    age = request.form.get("age", "").strip()
    gender = request.form.get("gender", "").strip()
    phone = request.form.get("phone", "").strip()
    address = request.form.get("address", "").strip()
    blood_group = request.form.get("blood_group", "").strip()

    if not all([name, age, gender, phone, blood_group]):
        flash("Please fill in all required donor fields.", "warning")
        return redirect(url_for("donors"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO Donors (name, age, gender, phone, address, blood_group)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (name, int(age), gender, phone, address, blood_group),
        )
        conn.commit()
        flash(f"Donor '{name}' ({blood_group}) added successfully.", "success")
    except Error as err:
        if conn:
            conn.rollback()
        flash(f"Could not add donor: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return redirect(url_for("donors"))


# ---------------------------------------------------------------------------
# Inventory (Part 4)
# ---------------------------------------------------------------------------

@app.route("/inventory")
def inventory():
    items = []
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT inventory_id, blood_group, available_units, last_updated "
            "FROM Blood_Inventory ORDER BY blood_group"
        )
        items = cursor.fetchall()
    except Error as err:
        flash(f"Error loading inventory: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return render_template("inventory.html", inventory=items)


# ---------------------------------------------------------------------------
# Blood Requests & Transaction Approval (Part 4)
# ---------------------------------------------------------------------------

@app.route("/requests", methods=["GET", "POST"])
@login_required
def blood_requests():
    if request.method == "POST":
        recipient_input = request.form.get("recipient_input", "").strip()
        blood_group_requested = request.form.get("blood_group_requested", "").strip()
        units_required = request.form.get("units_required", "").strip()
        recipient_age = request.form.get("recipient_age", "").strip()
        recipient_gender = request.form.get("recipient_gender", "").strip()
        recipient_phone = request.form.get("recipient_phone", "").strip()
        recipient_address = request.form.get("recipient_address", "").strip()

        if not all([recipient_input, blood_group_requested, units_required]):
            flash("All fields are required to create a blood request.", "warning")
            return redirect(url_for("blood_requests"))

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor()

            match = re.search(r"\(ID:\s*(\d+)\)$", recipient_input)
            if match:
                recipient_id = int(match.group(1))
            else:
                if not all([recipient_age, recipient_gender, recipient_phone, recipient_address]):
                    flash("For a new patient, please fill in Age, Gender, Phone, and Address.", "warning")
                    return redirect(url_for("blood_requests"))

                cursor.execute(
                    """
                    INSERT INTO Recipients (name, age, gender, phone, address)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        recipient_input,
                        int(recipient_age),
                        recipient_gender,
                        recipient_phone,
                        recipient_address,
                    ),
                )
                recipient_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO Blood_Requests (recipient_id, blood_group_requested, units_required, status)
                VALUES (%s, %s, %s, 'Pending')
                """,
                (recipient_id, blood_group_requested, int(units_required)),
            )

            conn.commit()
            flash("New blood request submitted (Pending).", "success")
        except Error as err:
            if conn:
                conn.rollback()
            flash(f"Could not create request: {err}", "danger")
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

        return redirect(url_for("blood_requests"))

    # GET: fetch all requests + recipients dropdown
    requests_list = []
    recipients_list = []
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT br.request_id, br.recipient_id, r.name AS recipient_name,
                   br.blood_group_requested, br.units_required,
                   br.request_date, br.status
            FROM Blood_Requests br
            JOIN Recipients r ON br.recipient_id = r.recipient_id
            ORDER BY FIELD(br.status, 'Pending', 'Approved', 'Rejected'), br.request_id DESC
            """
        )
        requests_list = cursor.fetchall()

        cursor.execute("SELECT recipient_id, name FROM Recipients ORDER BY name")
        recipients_list = cursor.fetchall()
    except Error as err:
        flash(f"Error loading blood requests: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return render_template(
        "requests.html",
        blood_requests=requests_list,
        recipients=recipients_list,
        blood_groups=BLOOD_GROUPS,
    )


@app.route("/requests/<int:request_id>/approve", methods=["POST"])
@login_required
def approve_request(request_id):
    """
    Calls the MySQL stored procedure ApproveBloodRequest(p_request_id, p_message),
    which executes START TRANSACTION, conditional stock UPDATE, status UPDATE,
    and COMMIT / ROLLBACK safely inside MySQL.
    """
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        # OUT parameter receives the status/error message from the procedure
        result_args = cursor.callproc("ApproveBloodRequest", [request_id, ""])
        conn.commit()

        message = result_args[1] or "Request processed."
        category = "success" if "approved" in message.lower() else "danger"
        flash(message, category)
    except Error as err:
        if conn:
            conn.rollback()
        flash(f"Transaction rolled back: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return redirect(url_for("blood_requests"))


@app.route("/requests/<int:request_id>/reject", methods=["POST"])
@login_required
def reject_request(request_id):
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE Blood_Requests SET status = 'Rejected' WHERE request_id = %s AND status = 'Pending'",
            (request_id,),
        )
        if cursor.rowcount == 0:
            conn.rollback()
            flash("Only Pending requests can be rejected.", "warning")
        else:
            conn.commit()
            flash(f"Request #{request_id} rejected.", "info")
    except Error as err:
        if conn:
            conn.rollback()
        flash(f"Could not reject request: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return redirect(url_for("blood_requests"))

# ---------------------------------------------------------------------------
# Donor & Patient Auth Routes (Part 2)
# ---------------------------------------------------------------------------

def user_login_required(view):
    """Redirect unauthenticated donors/patients to the user login page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("user_login"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("user_dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        role = request.form.get("role", "").strip()
        password = request.form.get("password", "")

        if not all([full_name, email, phone, role, password]):
            flash("All fields are required to create an account.", "warning")
            return redirect(url_for("register"))

        if role not in ("donor", "patient"):
            flash("Invalid role selected.", "danger")
            return redirect(url_for("register"))

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            password_hash = generate_password_hash(password)
            cursor.execute(
                """
                INSERT INTO Users (full_name, email, password_hash, role, phone)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (full_name, email, password_hash, role, phone),
            )
            conn.commit()
            flash("Account created! Please log in.", "success")
            return redirect(url_for("user_login"))
        except Error as err:
            if conn:
                conn.rollback()
            if err.errno == 1062:
                flash("An account with this email already exists.", "warning")
            else:
                flash(f"Could not create account: {err}", "danger")
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    return render_template("register.html")


@app.route("/user/login", methods=["GET", "POST"])
def user_login():
    if "user_id" in session:
        return redirect(url_for("user_dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = None
        cursor = None
        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT user_id, full_name, email, password_hash, role, phone FROM Users WHERE email = %s",
                (email,),
            )
            user = cursor.fetchone()

            if user and check_password_hash(user["password_hash"], password):
                session["user_id"] = user["user_id"]
                session["user_name"] = user["full_name"]
                session["user_role"] = user["role"]
                session["user_phone"] = user["phone"]
                flash(f"Welcome, {user['full_name']}!", "success")
                return redirect(url_for("user_dashboard"))

            flash("Invalid email or password.", "danger")
        except Error as err:
            flash(f"Database error during login: {err}", "danger")
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    return render_template("user_login.html")




@app.route("/user/dashboard")
@user_login_required
def user_dashboard():
    my_requests = []
    recipient_exists = False
    my_donations = []
    donor_exists = False
    donor_blood_group = None

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        if session.get("user_role") == "patient":
            cursor.execute(
                "SELECT recipient_id FROM Recipients WHERE phone = %s",
                (session.get("user_phone"),),
            )
            rec = cursor.fetchone()
            if rec:
                recipient_exists = True
                cursor.execute(
                    """
                    SELECT request_id, blood_group_requested, units_required, request_date, status
                    FROM Blood_Requests
                    WHERE recipient_id = %s
                    ORDER BY request_id DESC
                    """,
                    (rec["recipient_id"],),
                )
                my_requests = cursor.fetchall()

        elif session.get("user_role") == "donor":
            cursor.execute(
                "SELECT donor_id, blood_group FROM Donors WHERE phone = %s",
                (session.get("user_phone"),),
            )
            donor = cursor.fetchone()
            if donor:
                donor_exists = True
                donor_blood_group = donor["blood_group"]
                cursor.execute(
                    """
                    SELECT donation_id, blood_group, units_donated, donation_date, status
                    FROM Donations
                    WHERE donor_id = %s
                    ORDER BY donation_id DESC
                    """,
                    (donor["donor_id"],),
                )
                my_donations = cursor.fetchall()
    except Error as err:
        flash(f"Could not load dashboard data: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return render_template(
        "user_dashboard.html",
        my_requests=my_requests,
        recipient_exists=recipient_exists,
        my_donations=my_donations,
        donor_exists=donor_exists,
        donor_blood_group=donor_blood_group,
    )


@app.route("/user/request", methods=["POST"])
@user_login_required
def user_request_blood():
    if session.get("user_role") != "patient":
        flash("Only patient accounts can submit blood requests here.", "warning")
        return redirect(url_for("user_dashboard"))

    blood_group = request.form.get("blood_group_requested", "").strip()
    units = request.form.get("units_required", "").strip()
    age = request.form.get("age", "").strip()
    gender = request.form.get("gender", "").strip()
    address = request.form.get("address", "").strip()

    if not blood_group or not units:
        flash("Please select a blood group and units required.", "warning")
        return redirect(url_for("user_dashboard"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        phone = session.get("user_phone")
        name = session.get("user_name")

        cursor.execute("SELECT recipient_id FROM Recipients WHERE phone = %s", (phone,))
        rec = cursor.fetchone()

        if rec:
            recipient_id = rec["recipient_id"]
        else:
            if not all([age, gender, address]):
                flash("For your first request, please fill in Age, Gender, and Hospital / Address.", "warning")
                return redirect(url_for("user_dashboard"))

            cursor.execute(
                """
                INSERT INTO Recipients (name, age, gender, phone, address)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (name, int(age), gender, phone, address),
            )
            recipient_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO Blood_Requests (recipient_id, blood_group_requested, units_required, request_date, status)
            VALUES (%s, %s, %s, CURDATE(), 'Pending')
            """,
            (recipient_id, blood_group, int(units)),
        )
        conn.commit()
        flash("Blood request submitted! An admin will review it shortly.", "success")
    except Error as err:
        if conn:
            conn.rollback()
        flash(f"Could not submit request: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return redirect(url_for("user_dashboard"))


@app.route("/user/donate", methods=["POST"])
@user_login_required
def user_donate_blood():
    if session.get("user_role") != "donor":
        flash("Only donor accounts can log donations here.", "warning")
        return redirect(url_for("user_dashboard"))

    blood_group = request.form.get("blood_group", "").strip()
    units = request.form.get("units_donated", "").strip()
    age = request.form.get("age", "").strip()
    gender = request.form.get("gender", "").strip()
    address = request.form.get("address", "").strip()

    if not units:
        flash("Please enter the units donated.", "warning")
        return redirect(url_for("user_dashboard"))

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        phone = session.get("user_phone")
        name = session.get("user_name")

        cursor.execute("SELECT donor_id, blood_group FROM Donors WHERE phone = %s", (phone,))
        donor = cursor.fetchone()

        if donor:
            donor_id = donor["donor_id"]
            blood_group = donor["blood_group"]
        else:
            if not all([blood_group, age, gender, address]):
                flash("For your first donation, please fill in Blood Group, Age, Gender, and Address.", "warning")
                return redirect(url_for("user_dashboard"))

            cursor.execute(
                """
                INSERT INTO Donors (name, blood_group, age, gender, phone, address)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (name, blood_group, int(age), gender, phone, address),
            )
            donor_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO Donations (donor_id, blood_group, units_donated, donation_date, status)
            VALUES (%s, %s, %s, CURDATE(), 'Pending')
            """,
            (donor_id, blood_group, int(units)),
        )
        conn.commit()
        flash("Donation logged! Thank you for donating with LifeLink.", "success")
    except Error as err:
        if conn:
            conn.rollback()
        flash(f"Could not log donation: {err}", "danger")
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

    return redirect(url_for("user_dashboard"))
if __name__ == "__main__":
    app.run(debug=True, port=5000)
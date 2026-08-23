import os
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import (
    LoginManager, login_user, logout_user, login_required, current_user
)
from sqlalchemy.exc import IntegrityError
from models import db, User, DriverProfile, Booking, StatusLog, Payment, Review, Message

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "app.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "กรุณาเข้าสู่ระบบก่อนใช้งาน"
login_manager.login_message_category = "error"


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


STATUS_LABELS = {
    "pending": "รอจับคู่คนขับ",
    "matched": "จับคู่แล้ว รอคนขับมารับ",
    "en_route": "กำลังเดินทางไปโรงพยาบาล",
    "arrived": "ถึงโรงพยาบาลแล้ว",
    "completed": "จบงานแล้ว",
    "cancelled": "ยกเลิกแล้ว",
}
app.jinja_env.globals.update(STATUS_LABELS=STATUS_LABELS)


def calc_fare(driver_profile: DriverProfile, distance_km: float) -> float:
    """คำนวณค่าโดยสารโดยประมาณจากอัตราของคนขับแต่ละคน"""
    base = driver_profile.base_fare if driver_profile else 100.0
    rate = driver_profile.per_km_rate if driver_profile else 10.0
    return round(base + rate * max(distance_km, 0), 2)


def add_status_log(booking: Booking, status: str, note: str = ""):
    db.session.add(StatusLog(booking_id=booking.id, status=status, note=note))


# ---------------------------------------------------------------- หน้าแรก
@app.route("/")
def index():
    if current_user.is_authenticated:
        if current_user.role == "patient":
            return redirect(url_for("patient_dashboard"))
        if current_user.role == "driver":
            return redirect(url_for("driver_dashboard"))
        if current_user.role == "admin":
            return redirect(url_for("admin_dashboard"))
    return render_template("index.html")


# ---------------------------------------------------------------- สมัคร/เข้าสู่ระบบ
@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "POST":
        role = request.form.get("role")
        phone = request.form.get("phone", "").strip()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")

        if not (role and phone and full_name and password):
            flash("กรุณากรอกข้อมูลให้ครบถ้วน", "error")
            return redirect(url_for("register"))

        if User.query.filter_by(phone=phone).first():
            flash("เบอร์โทรนี้มีผู้ใช้งานแล้ว", "error")
            return redirect(url_for("register"))

        email = request.form.get("email") or None
        if email and User.query.filter_by(email=email).first():
            flash("อีเมลนี้มีผู้ใช้งานแล้ว กรุณาใช้อีเมลอื่นหรือเว้นว่างไว้", "error")
            return redirect(url_for("register"))

        user = User(full_name=full_name, phone=phone, role=role, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.flush()  # ให้ได้ user.id ก่อน commit

        if role == "driver":
            profile = DriverProfile(
                user_id=user.id,
                vehicle_type=request.form.get("vehicle_type", ""),
                vehicle_plate=request.form.get("vehicle_plate", ""),
                license_number=request.form.get("license_number", ""),
            )
            db.session.add(profile)

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("ไม่สามารถสมัครสมาชิกได้ กรุณาตรวจสอบข้อมูลแล้วลองใหม่อีกครั้ง", "error")
            return redirect(url_for("register"))
        login_user(user)
        flash("สมัครสมาชิกสำเร็จ", "success")
        return redirect(url_for("index"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(phone=phone).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("index"))
        flash("เบอร์โทรหรือรหัสผ่านไม่ถูกต้อง", "error")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


# ---------------------------------------------------------------- ฝั่งผู้ป่วย
@app.route("/patient/dashboard")
@login_required
def patient_dashboard():
    if current_user.role != "patient":
        abort(403)
    bookings = (Booking.query.filter_by(patient_id=current_user.id)
                .order_by(Booking.created_at.desc()).all())
    return render_template("patient_dashboard.html", bookings=bookings)


@app.route("/patient/book", methods=["GET", "POST"])
@login_required
def new_booking():
    if current_user.role != "patient":
        abort(403)

    if request.method == "POST":
        try:
            distance_km = float(request.form.get("distance_km", 0))
        except ValueError:
            distance_km = 0.0

        scheduled_raw = request.form.get("scheduled_time")
        scheduled_time = (
            datetime.fromisoformat(scheduled_raw) if scheduled_raw else datetime.utcnow()
        )

        booking = Booking(
            patient_id=current_user.id,
            pickup_address=request.form.get("pickup_address", ""),
            hospital_name=request.form.get("hospital_name", ""),
            destination_address=request.form.get("destination_address", ""),
            notes=request.form.get("notes", ""),
            scheduled_time=scheduled_time,
            distance_km=distance_km,
            estimated_fare=round(100 + 10 * max(distance_km, 0), 2),  # ราคาประมาณการก่อนจับคู่
            status="pending",
        )
        db.session.add(booking)

        # จำข้อมูลล่าสุดไว้ในโปรไฟล์ผู้ป่วย เพื่อเติมฟอร์มให้อัตโนมัติครั้งถัดไป
        current_user.last_pickup_address = booking.pickup_address
        current_user.last_hospital_name = booking.hospital_name
        current_user.last_destination_address = booking.destination_address

        db.session.flush()
        add_status_log(booking, "pending", "สร้างคำขอ")
        db.session.commit()
        flash("สร้างคำขอเรียบร้อย กำลังหาคนขับให้คุณ", "success")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    return render_template("new_booking.html")


# ---------------------------------------------------------------- ฝั่งคนขับ/อาสาสมัคร
@app.route("/driver/dashboard")
@login_required
def driver_dashboard():
    if current_user.role != "driver":
        abort(403)

    profile = current_user.driver_profile
    available_jobs = (Booking.query.filter_by(status="pending")
                       .order_by(Booking.scheduled_time.asc()).all())
    my_jobs = (Booking.query.filter_by(driver_id=current_user.id)
               .filter(Booking.status.notin_(["completed", "cancelled"]))
               .order_by(Booking.scheduled_time.asc()).all())
    return render_template(
        "driver_dashboard.html",
        profile=profile, available_jobs=available_jobs, my_jobs=my_jobs
    )


@app.route("/driver/toggle-availability", methods=["POST"])
@login_required
def toggle_availability():
    if current_user.role != "driver":
        abort(403)
    profile = current_user.driver_profile
    if not profile.is_verified:
        flash("บัญชีของคุณยังไม่ได้รับการยืนยันจากแอดมิน ยังไม่สามารถออนไลน์รับงานได้", "error")
        return redirect(url_for("driver_dashboard"))
    profile.is_available = not profile.is_available
    db.session.commit()
    return redirect(url_for("driver_dashboard"))


@app.route("/driver/accept/<int:booking_id>", methods=["POST"])
@login_required
def accept_booking(booking_id):
    if current_user.role != "driver":
        abort(403)
    booking = Booking.query.get_or_404(booking_id)
    profile = current_user.driver_profile

    if not profile or not profile.is_verified:
        flash("บัญชีของคุณยังไม่ได้รับการยืนยันตัวตน", "error")
        return redirect(url_for("driver_dashboard"))

    if not profile.is_available:
        flash("กรุณากดออนไลน์รับงานก่อนจึงจะรับงานได้", "error")
        return redirect(url_for("driver_dashboard"))

    if booking.status != "pending":
        flash("งานนี้ถูกจับคู่ไปแล้ว", "error")
        return redirect(url_for("driver_dashboard"))

    booking.driver_id = current_user.id
    booking.status = "matched"
    booking.matched_at = datetime.utcnow()
    booking.estimated_fare = calc_fare(profile, booking.distance_km)
    add_status_log(booking, "matched", f"คนขับ {current_user.full_name} รับงาน")

    payment = Payment(booking_id=booking.id, amount=booking.estimated_fare, status="unpaid")
    db.session.add(payment)
    db.session.commit()

    flash("รับงานสำเร็จ", "success")
    return redirect(url_for("booking_detail", booking_id=booking.id))


@app.route("/booking/<int:booking_id>/update-status", methods=["POST"])
@login_required
def update_status(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id != booking.driver_id:
        abort(403)

    next_status_map = {"matched": "en_route", "en_route": "arrived", "arrived": "completed"}
    new_status = next_status_map.get(booking.status)
    if not new_status:
        flash("ไม่สามารถเปลี่ยนสถานะได้อีก", "error")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    booking.status = new_status
    if new_status == "completed":
        booking.completed_at = datetime.utcnow()
    add_status_log(booking, new_status)
    db.session.commit()
    return redirect(url_for("booking_detail", booking_id=booking.id))


@app.route("/booking/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id not in (booking.patient_id, booking.driver_id):
        abort(403)
    if booking.status in ("completed", "cancelled"):
        flash("ไม่สามารถยกเลิกงานนี้ได้แล้ว", "error")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    booking.status = "cancelled"
    add_status_log(booking, "cancelled", f"ยกเลิกโดย {current_user.full_name}")
    db.session.commit()
    flash("ยกเลิกคำขอแล้ว", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- รายละเอียด/ติดตามงาน (ใช้ร่วมกันทั้งสองฝั่ง)
STATUS_ORDER = ["pending", "matched", "en_route", "arrived", "completed"]


def build_timeline(booking: Booking):
    """เตรียมข้อมูล timeline ให้เทมเพลตแสดงผลง่ายๆ โดยไม่ต้องคำนวณใน Jinja"""
    logs_by_status = {log.status: log for log in booking.status_logs}
    current_index = (
        STATUS_ORDER.index(booking.status) if booking.status in STATUS_ORDER else -1
    )
    steps = []
    for i, step in enumerate(STATUS_ORDER):
        steps.append({
            "status": step,
            "label": STATUS_LABELS[step],
            "log": logs_by_status.get(step),
            "done": i < current_index or booking.status == "completed",
            "current": i == current_index,
        })
    return steps


@app.route("/booking/<int:booking_id>")
@login_required
def booking_detail(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id not in (booking.patient_id, booking.driver_id) and current_user.role != "admin":
        abort(403)
    timeline = build_timeline(booking)
    return render_template("booking_detail.html", booking=booking, timeline=timeline)


# ---------------------------------------------------------------- การชำระเงิน (โหมดจำลอง)
@app.route("/booking/<int:booking_id>/pay", methods=["GET", "POST"])
@login_required
def pay_booking(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id != booking.patient_id:
        abort(403)
    payment = booking.payment
    if not payment:
        abort(404)

    if request.method == "POST":
        # จุดนี้คือตำแหน่งที่จะเสียบ payment gateway จริง เช่น Omise / 2C2P / PromptPay QR
        # ปัจจุบันเป็นโหมดจำลองสำหรับทดสอบ flow เท่านั้น
        payment.status = "paid"
        payment.paid_at = datetime.utcnow()
        payment.transaction_ref = f"MOCK-{booking.id}-{int(datetime.utcnow().timestamp())}"
        db.session.commit()
        flash("ชำระเงินสำเร็จ (โหมดจำลอง)", "success")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    return render_template("pay_booking.html", booking=booking, payment=payment)


# ---------------------------------------------------------------- รีวิว
@app.route("/booking/<int:booking_id>/review", methods=["GET", "POST"])
@login_required
def review_booking(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id != booking.patient_id:
        abort(403)
    if booking.status != "completed":
        flash("รีวิวได้หลังจบงานเท่านั้น", "error")
        return redirect(url_for("booking_detail", booking_id=booking.id))
    if booking.review:
        flash("รีวิวไปแล้ว", "error")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    if request.method == "POST":
        rating = int(request.form.get("rating", 5))
        review = Review(booking_id=booking.id, rating=rating,
                         comment=request.form.get("comment", ""))
        db.session.add(review)

        profile = booking.driver.driver_profile
        total_points = profile.rating_avg * profile.rating_count + rating
        profile.rating_count += 1
        profile.rating_avg = round(total_points / profile.rating_count, 2)

        db.session.commit()
        flash("ขอบคุณสำหรับรีวิว", "success")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    return render_template("review_booking.html", booking=booking)


# ---------------------------------------------------------------- แชทระหว่างผู้ป่วยกับคนขับ
@app.route("/booking/<int:booking_id>/chat", methods=["GET", "POST"])
@login_required
def booking_chat(booking_id):
    booking = Booking.query.get_or_404(booking_id)
    if current_user.id not in (booking.patient_id, booking.driver_id):
        abort(403)
    if booking.status in ("pending", "cancelled"):
        flash("แชทจะเปิดใช้งานได้หลังจากจับคู่กับคนขับแล้ว", "error")
        return redirect(url_for("booking_detail", booking_id=booking.id))

    if request.method == "POST":
        content = request.form.get("content", "").strip()
        if content:
            db.session.add(Message(booking_id=booking.id, sender_id=current_user.id, content=content))
            db.session.commit()
        return redirect(url_for("booking_chat", booking_id=booking.id))

    messages = (Message.query.filter_by(booking_id=booking.id)
                .order_by(Message.created_at.asc()).all())
    return render_template("booking_chat.html", booking=booking, messages=messages)


# ---------------------------------------------------------------- แอดมิน: ยืนยันตัวตนคนขับ
@app.route("/admin/dashboard")
@login_required
def admin_dashboard():
    if current_user.role != "admin":
        abort(403)
    pending_drivers = (DriverProfile.query.filter_by(is_verified=False).all())
    all_bookings = Booking.query.order_by(Booking.created_at.desc()).limit(50).all()
    return render_template("admin_dashboard.html",
                            pending_drivers=pending_drivers, all_bookings=all_bookings)


@app.route("/admin/verify-driver/<int:profile_id>", methods=["POST"])
@login_required
def verify_driver(profile_id):
    if current_user.role != "admin":
        abort(403)
    profile = DriverProfile.query.get_or_404(profile_id)
    profile.is_verified = True
    db.session.commit()
    flash("ยืนยันตัวตนคนขับเรียบร้อย", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/users")
@login_required
def admin_users():
    if current_user.role != "admin":
        abort(403)
    patients = User.query.filter_by(role="patient").order_by(User.created_at.desc()).all()
    drivers = User.query.filter_by(role="driver").order_by(User.created_at.desc()).all()
    return render_template("admin_users.html", patients=patients, drivers=drivers)


@app.route("/admin/earnings")
@login_required
def admin_earnings():
    if current_user.role != "admin":
        abort(403)
    drivers = User.query.filter_by(role="driver").all()
    earnings = []
    for driver in drivers:
        paid_bookings = [
            b for b in driver.bookings_as_driver
            if b.payment and b.payment.status == "paid"
        ]
        total = sum(b.payment.amount for b in paid_bookings)
        earnings.append({
            "driver": driver,
            "trip_count": len(paid_bookings),
            "total": round(total, 2),
        })
    earnings.sort(key=lambda e: e["total"], reverse=True)
    return render_template("admin_earnings.html", earnings=earnings)


# ---------------------------------------------------------------- ตั้งต้นฐานข้อมูล + admin เริ่มต้น
def bootstrap_db():
    db.create_all()
    if not User.query.filter_by(role="admin").first():
        admin = User(full_name="ผู้ดูแลระบบ", phone="0000000000", role="admin")
        admin.set_password("admin1234")
        db.session.add(admin)
        db.session.commit()
        print(">> สร้างบัญชีแอดมินเริ่มต้นแล้ว: เบอร์โทร 0000000000 / รหัสผ่าน admin1234")


if __name__ == "__main__":
    with app.app_context():
        bootstrap_db()
    app.run(debug=True, host="0.0.0.0", port=5000)

from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


# ---------- ผู้ใช้ ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # 'patient' | 'driver' | 'admin'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # จำข้อมูลคำขอล่าสุดของผู้ป่วย เพื่อเติมฟอร์มให้อัตโนมัติในครั้งถัดไป
    last_pickup_address = db.Column(db.String(255), nullable=True)
    last_hospital_name = db.Column(db.String(255), nullable=True)
    last_destination_address = db.Column(db.String(255), nullable=True)

    driver_profile = db.relationship("DriverProfile", backref="user", uselist=False)
    bookings_as_patient = db.relationship(
        "Booking", foreign_keys="Booking.patient_id", backref="patient"
    )
    bookings_as_driver = db.relationship(
        "Booking", foreign_keys="Booking.driver_id", backref="driver"
    )

    def set_password(self, raw_password):
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)


# ---------- ข้อมูลเพิ่มเติมของคนขับ/อาสาสมัคร ----------
class DriverProfile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), unique=True, nullable=False)
    vehicle_type = db.Column(db.String(50))       # เช่น รถเก๋ง, รถตู้, รถพยาบาลเอกชน
    vehicle_plate = db.Column(db.String(30))
    license_number = db.Column(db.String(50))
    is_verified = db.Column(db.Boolean, default=False)   # แอดมินตรวจสอบเอกสารแล้ว
    is_available = db.Column(db.Boolean, default=False)  # กำลังออนไลน์รับงานอยู่ไหม
    base_fare = db.Column(db.Float, default=100.0)        # ค่าโดยสารเริ่มต้น (บาท)
    per_km_rate = db.Column(db.Float, default=10.0)       # บาทต่อกิโลเมตร
    rating_avg = db.Column(db.Float, default=5.0)
    rating_count = db.Column(db.Integer, default=0)


# ---------- คำขอ/งานพาไปโรงพยาบาล ----------
class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    driver_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    pickup_address = db.Column(db.String(255), nullable=False)
    hospital_name = db.Column(db.String(255), nullable=False)
    destination_address = db.Column(db.String(255), nullable=False)
    notes = db.Column(db.Text)                 # เช่น ต้องใช้วีลแชร์, มีผู้ติดตาม 1 คน
    scheduled_time = db.Column(db.DateTime, nullable=False)

    distance_km = db.Column(db.Float, default=0.0)
    estimated_fare = db.Column(db.Float, default=0.0)

    # pending -> matched -> en_route -> arrived -> completed  (หรือ cancelled)
    status = db.Column(db.String(20), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    matched_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)

    payment = db.relationship("Payment", backref="booking", uselist=False)
    status_logs = db.relationship("StatusLog", backref="booking", order_by="StatusLog.created_at")
    review = db.relationship("Review", backref="booking", uselist=False)


# ---------- ประวัติการเปลี่ยนสถานะ (สำหรับ timeline ติดตามงาน) ----------
class StatusLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# ---------- การชำระเงิน ----------
class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), unique=True, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    method = db.Column(db.String(20), default="mock")  # mock | promptpay | credit_card ฯลฯ
    status = db.Column(db.String(20), default="unpaid")  # unpaid | paid | refunded
    paid_at = db.Column(db.DateTime, nullable=True)
    transaction_ref = db.Column(db.String(100), nullable=True)


# ---------- รีวิวหลังจบงาน ----------
class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), unique=True, nullable=False)
    rating = db.Column(db.Integer, nullable=False)  # 1-5
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# ---------- ข้อความแชทระหว่างผู้ป่วยกับคนขับ ----------
class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    booking = db.relationship("Booking", backref="messages")
    sender = db.relationship("User")

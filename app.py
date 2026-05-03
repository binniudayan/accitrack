from flask import Flask, jsonify, request,render_template
from flask_cors import CORS
import mysql.connector
from mysql.connector import Error
from datetime import datetime, date, time, timedelta

import os
import math

# Configure Flask to serve HTML and CSS files directly from the parent directory
base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
app = Flask(__name__, static_folder=base_dir, static_url_path='/')

CORS(app)
@app.route("/")
def home():
    return app.send_static_file("login.html")

# ---------------- DATABASE CONNECTION ----------------
def get_db_connection():
    try:
        return mysql.connector.connect(
            host="localhost",
            user="root",
            password="",
            database="accitrack"
        )
    except Error as e:
        print(f"Database Error: {e}")
        return None

import decimal

# ---------------- HELPER TO SERIALIZE ACCIDENTS ----------------
def serialize_accident(accident):
    """
    Converts date and time objects to strings and adds days_since_accident safely.
    Handles datetime.date, datetime.time, and timedelta from MySQL TIME columns.
    """
    if not accident:
        return None

    serialized = dict(accident)

    # Accident date → string
    acc_date = serialized.get("date")
    if acc_date:
        if isinstance(acc_date, datetime):
            acc_date_only = acc_date.date()
            serialized["date"] = acc_date.strftime("%Y-%m-%d")
        elif isinstance(acc_date, date):
            acc_date_only = acc_date
            serialized["date"] = acc_date.isoformat()
        else:
            acc_date_only = None

        if acc_date_only:
            today = datetime.now().date()
            serialized["days_since_accident"] = (today - acc_date_only).days

    # Accident time → string
    acc_time = serialized.get("time")
    if isinstance(acc_time, time):
        serialized["time"] = acc_time.strftime("%H:%M:%S")
    elif isinstance(acc_time, timedelta):
        # Convert timedelta to HH:MM:SS
        total_seconds = int(acc_time.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        serialized["time"] = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    # Handle decimals (like latitude and longitude)
    for key, val in list(serialized.items()):
        if isinstance(val, decimal.Decimal):
            serialized[key] = float(val)

    return serialized

# ---------------- LOGIN API ----------------
@app.route("/api/login", methods=["POST"])
def login():
    data = request.json
    username = data.get("username")
    password = data.get("password")

    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        cursor = conn.cursor(dictionary=True)
        query = """
        SELECT username, role 
        FROM users 
        WHERE username = %s AND password = %s
        """
        cursor.execute(query, (username, password))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user:
            return jsonify({
                "status": "success",
                "username": user["username"],
                "role": user["role"]
            }), 200
        else:
            return jsonify({
                "status": "error",
                "message": "Invalid credentials"
            }), 401

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ---------------- GET ALL ACCIDENTS ----------------
@app.route("/api/accidents", methods=["GET"])
def get_accidents():
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        cursor = conn.cursor(dictionary=True)
        query = """
        SELECT *
        FROM accidents
        ORDER BY id DESC
        """
        cursor.execute(query)
        accidents = cursor.fetchall()
        cursor.close()
        conn.close()

        # Serialize all accidents safely
        accidents_serialized = [serialize_accident(a) for a in accidents]

        # 🔍 DEBUG: check types of all fields before returning
        for a in accidents_serialized:
            if a:
                print({k: (type(v), v) for k, v in a.items()})

        return jsonify(accidents_serialized)

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ---------------- GET ACCIDENT BY ID ----------------
@app.route("/api/accidents/<int:accident_id>", methods=["GET"])
def get_accident_by_id(accident_id):
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        cursor = conn.cursor(dictionary=True)
        query = """
        SELECT *
        FROM accidents
        WHERE id = %s
        """
        cursor.execute(query, (accident_id,))
        accident = cursor.fetchone()
        cursor.close()
        conn.close()

        if accident:
            return jsonify(serialize_accident(accident))
        else:
            return jsonify({"error": "Accident not found"}), 404

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ---------------- UPDATE ACCIDENT STATUS ----------------
@app.route("/api/accidents/<int:accident_id>/status", methods=["PUT"])
def update_accident_status(accident_id):
    data = request.json
    new_status = data.get("status")
    
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Database connection failed"}), 500
        
    try:
        cursor = conn.cursor()
        query = "UPDATE accidents SET status = %s WHERE id = %s"
        cursor.execute(query, (new_status, accident_id))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"message": "Status updated successfully"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ---------------- DISTANCE UTILITY ----------------
def haversine(lat1, lon1, lat2, lon2):
    R = 6371  # Earth radius in kilometers
    dLat = math.radians(lat2 - lat1)
    dLon = math.radians(lon2 - lon1)
    a = math.sin(dLat/2) * math.sin(dLat/2) + \
        math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * \
        math.sin(dLon/2) * math.sin(dLon/2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
    return R * c

# ---------------- REPORT NEW ACCIDENT ----------------
@app.route("/api/accidents/report", methods=["POST"])
def report_accident():
    data = request.json
    lat = float(data.get("latitude", 0.0))
    lon = float(data.get("longitude", 0.0))
    severity = data.get("severity", "Severe")
    
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Database connection failed"}), 500
        
    try:
        cursor = conn.cursor(dictionary=True)
        
        # 1. Fetch all hospitals and police stations
        cursor.execute("SELECT * FROM hospitals")
        hospitals = cursor.fetchall()
        
        cursor.execute("SELECT * FROM police_stations")
        police_stations = cursor.fetchall()
        
        if not hospitals or not police_stations:
            cursor.close()
            conn.close()
            return jsonify({"error": "No hospitals or police stations found in DB"}), 400

        # 2. Find nearest hospital
        nearest_hospital = None
        min_hosp_dist = float('inf')
        for h in hospitals:
            dist = haversine(lat, lon, float(h['latitude']), float(h['longitude']))
            if dist < min_hosp_dist:
                min_hosp_dist = dist
                nearest_hospital = h

        # 3. Find nearest police station
        nearest_police = None
        min_pol_dist = float('inf')
        for p in police_stations:
            dist = haversine(lat, lon, float(p['latitude']), float(p['longitude']))
            if dist < min_pol_dist:
                min_pol_dist = dist
                nearest_police = p

        # 4. Insert accident into database
        now = datetime.now()
        acc_date = now.date()
        acc_time = now.strftime("%H:%M:%S")
        status = "pending"
        location_str = f"Lat: {lat:.4f}, Lon: {lon:.4f}"
        
        insert_query = """
        INSERT INTO accidents (date, time, location, latitude, longitude, severity, status, assigned_police_id, assigned_hospital_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(insert_query, (
            acc_date.isoformat(),
            acc_time,
            location_str,
            lat,
            lon,
            severity,
            status,
            nearest_police.get('username') or nearest_police.get('station_name') or 'Unknown Police',
            nearest_hospital.get('username') or nearest_hospital.get('name', 'Unknown Hospital')
        ))
        conn.commit()
        
        # 5. Simulate alerts
        print("\n" + "="*50)
        print("🚨 NEW ACCIDENT DETECTED! 🚨")
        print(f"Location: {location_str}")
        print(f"Severity: {severity}")
        print(f"Nearest Hospital: {nearest_hospital['name']} (Phone: {nearest_hospital['phone']}) - Distance: {min_hosp_dist:.2f} km")
        print(f"Nearest Police Station: {nearest_police.get('station_name') or nearest_police.get('name', 'Unknown')} (Phone: {nearest_police['phone']}) - Distance: {min_pol_dist:.2f} km")
        print("SMS & Application Alerts Sent!")
        print("="*50 + "\n")
        
        cursor.close()
        conn.close()
        
        return jsonify({
            "message": "Accident reported successfully",
            "hospital_notified": nearest_hospital['name'],
            "police_notified": nearest_police.get('station_name') or nearest_police.get('name', 'Unknown')
        }), 201

    except Exception as e:
        print(f"Error reporting accident: {e}")
        return jsonify({"error": str(e)}), 500

# ---------------- RUN SERVER ----------------
if __name__ == "__main__":
    app.run(debug=True, port=5000)
from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from flask_mysqldb import MySQL
from werkzeug.security import check_password_hash
from pyngrok import ngrok
import paho.mqtt.client as mqtt
from datetime import datetime
import time

app = Flask(__name__)
app.secret_key = "skripsi_pipa_rahasia_irvan"

# =====================================================================
# 1. KONFIGURASI DATABASE BARU (db_proteksi_pipa)
# =====================================================================
app.config['MYSQL_HOST'] = 'localhost'
app.config['MYSQL_USER'] = 'root'
app.config['MYSQL_PASSWORD'] = 'Kroco12345'
app.config['MYSQL_DB'] = 'db_proteksi_pipa'
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'
mysql = MySQL(app)

# =====================================================================
# 2. STATE & VARIABEL GLOBAL RAM
# =====================================================================
latest_data = {
    "pressure": 0.0,
    "flow_in": 0.0,
    "flow_out": 0.0,
    "selisih_flow": 0.0,
    "leak_status": "AMAN",
    "pump_status": "OFF",
    "valve_status": "OPEN",
    "last_update": 0
}

# =====================================================================
# 3. KONEKSI & OTOMATISASI DATA MQTT
# =====================================================================
mqtt_client = mqtt.Client()


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        client.subscribe("skripsi/monitoring")
        print("[MQTT] Terhubung & Subscribe ke Topik skripsi/monitoring")


def on_message(client, userdata, msg):
    import json
    try:
        data = json.loads(msg.payload.decode())
        latest_data["pressure"] = float(data.get("pressure", 0.0))
        latest_data["flow_in"] = float(data.get("flow_in", 0.0))
        latest_data["flow_out"] = float(data.get("flow_out", 0.0))
        latest_data["selisih_flow"] = abs(latest_data["flow_in"] - latest_data["flow_out"])
        latest_data["leak_status"] = data.get("leak_status", "AMAN")
        latest_data["pump_status"] = data.get("pump_status", "OFF")
        latest_data["valve_status"] = data.get("valve_status", "OPEN")
        # Update waktu setiap kali ada data valid yang masuk
        latest_data["last_update"] = time.time()

        # Otomatis Simpan Riwayat Log ke Database MySQL
        with app.app_context():
            cur = mysql.connection.cursor()
            cur.execute(
                """INSERT INTO monitoring 
                   (pressure, flow_in, flow_out, selisih_flow, leak_status, pump_status, valve_status) 
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (latest_data['pressure'], latest_data['flow_in'], latest_data['flow_out'],
                 latest_data['selisih_flow'], latest_data['leak_status'], latest_data['pump_status'],
                 latest_data['valve_status'])
            )
            mysql.connection.commit()
            cur.close()
    except Exception as e:
        print("[MQTT Error] Gagal memproses JSON data:", e)


mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message


# =====================================================================
# 4. LOGIKA ROUTING WEB INTERFACE
# =====================================================================
@app.route("/")
def index():
    if 'login' in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        cur = mysql.connection.cursor()
        cur.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()

        # Sinkronisasi dengan enkripsi password bawaan SQL baru kamu
        if user and check_password_hash(user["password"], password):
            session["login"] = True
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))

        return render_template("login.html", error="Username atau password salah.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
def dashboard():
    if 'login' not in session:
        return redirect(url_for("login"))

    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM monitoring ORDER BY id DESC LIMIT 1")
    data_terbaru = cur.fetchone()
    cur.close()

    if not data_terbaru:
        data_terbaru = {"pressure": 0.0, "flow_in": 0.0, "flow_out": 0.0, "leak_status": "TIDAK ADA DATA",
                        "pump_status": "OFF", "valve_status": "OPEN"}

    return render_template("index.html", data=data_terbaru)


@app.route("/get_data")
def get_data():
    # --- PERBAIKAN BUG HP "TERHUBUNG" (SERVER-SIDE TIMEOUT) ---
    # Cek apakah data terakhir sudah berlalu lebih dari 10 detik
    if latest_data["last_update"] > 0:
        waktu_sekarang = time.time()
        selisih_waktu = waktu_sekarang - latest_data["last_update"]

        # Jika alat tidak mengirim data lebih dari 10 detik = OFFLINE
        if selisih_waktu > 6:
            latest_data["last_update"] = 0  # Nol kan status update
            latest_data["pressure"] = 0.0
            latest_data["flow_in"] = 0.0
            latest_data["flow_out"] = 0.0
            latest_data["selisih_flow"] = 0.0
            latest_data["leak_status"] = "OFFLINE"
            latest_data["pump_status"] = "-"
            latest_data["valve_status"] = "-"

    return jsonify(latest_data)


@app.route("/control/<device>/<action>")
def control_device(device, action):
    # Mengirim instruksi balik dari Web ke Hardware ESP32 via MQTT
    command = f"{device}:{action}"
    mqtt_client.publish("skripsi/control", command)
    return jsonify({"status": "Success", "message": f"Perintah {command} terkirim."})


# =====================================================================
# 5. EXECUTION ENGINE
# =====================================================================
if __name__ == "__main__":
    mqtt_client.connect("broker.hivemq.com", 1883, 60)
    mqtt_client.loop_start()
    try:
        ngrok.kill()
        public_url = ngrok.connect(5000).public_url
        print(f"\n[+] INTERFACE ONLINE: {public_url}\n")
    except:
        print("[Ngrok] Dilewati, berjalan di server lokal.")

    app.run(port=5000, debug=True, use_reloader=False)
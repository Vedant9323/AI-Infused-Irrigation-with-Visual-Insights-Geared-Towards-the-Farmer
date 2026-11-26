# import the necessary packages
import smtplib
from email.mime.text import MIMEText
from history import get_activity_summary
from history import get_crop_irrigation_stats
from history import get_crop_selection_stats

from history import (
    init_tables,
    log_manual,
    log_ai,
    get_combined_history,
    get_manual_history_dict,
    get_ai_history_dict
)

from flask import Flask, render_template, redirect, url_for, request, session, Response, flash, jsonify
from werkzeug.utils import secure_filename
import sqlite3
import pandas as pd
from datetime import datetime
import os
import threading
import time
import os
from dotenv import load_dotenv
from openai import OpenAI



from utils import *
from firebaseTest import *
from diseasePred import *
from utils import predict
# In your Flask route for the analysis page

name = ''
run = 1
init_tables()
app = Flask(__name__)

current_crop = None
last_logged_crop = None
app.secret_key = '1234'
app.config["CACHE_TYPE"] = "null"
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

load_dotenv()
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
# ---------------- GLOBAL VARIABLES ---------------- #

current_mode = "MANUAL"
ai_thread_running = True
last_pump_state = None
MOISTURE_THRESHOLD = 95

CROP_THRESHOLDS = {
    "wheat": 60,
    "rice": 80,
    "cotton": 55,
    "sugarcane": 70,
    "maize": 65
}


   


def compute_wni(temp, humidity, moisture, crop):
    sm = float(moisture) / 100
    t = float(temp) / 50
    h = float(humidity) / 100

    config = {
        "wheat": {"alpha": 0.4, "beta": 0.3, "threshold": 0.9},
        "rice": {"alpha": 0.6, "beta": 0.1, "threshold": 0.4},
        "cotton": {"alpha": 0.5, "beta": 0.4, "threshold": 0.65},
        "sugarcane": {"alpha": 0.6, "beta": 0.2, "threshold": 0.55},
        "maize": {"alpha": 0.45, "beta": 0.25, "threshold": 0.6}
    }

    cfg = config.get(crop)

    if not cfg:
        print("Invalid crop, using default")
        cfg = {"alpha": 0.5, "beta": 0.3, "threshold": 0.6}

    wni = (1 - sm) + (cfg["alpha"] * t) - (cfg["beta"] * h)

    return wni, cfg["threshold"]


from datetime import datetime

def auto_control_loop():
    global current_mode, current_crop, last_pump_state, last_logged_crop

    while True:
        try:
            print("\n================ SYSTEM CYCLE ================")
            print(f"[TIME    ] {datetime.now().strftime('%H:%M:%S')}")
            print(f"[MODE    ] {current_mode}")

            # ================= AI MODE =================
            if current_mode == "AI" and current_crop is not None:

                temp, humidity, moisture = readFirebase()
                wni, threshold = compute_wni(temp, humidity, moisture, current_crop)

                print(f"[CROP    ] {current_crop}")
                print(f"[SENSORS ] T={temp}°C | H={humidity}% | M={moisture}%")
                print(f"[WNI     ] {wni:.2f} | Thr={threshold}")

                # 🔹 Determine new state
                if wni > threshold:
                    new_state = 1
                    reason = f"WNI={wni:.2f} > Thr={threshold} → Irrigation Started"
                    print("[DECISION] Pump ON")
                else:
                    new_state = 0
                    reason = f"WNI={wni:.2f} ≤ Thr={threshold} → No Watering Needed"
                    print("[DECISION] Pump OFF")

                # 🔥 STORE PREVIOUS STATE
                prev_state = last_pump_state

                # 🔹 Pump control (only if changed)
                if prev_state != new_state:
                    writeFirebase(new_state)
                    last_pump_state = new_state

                    if new_state == 1:
                        print("[PUMP    ] ON")
                    else:
                        print("[PUMP    ] OFF")
                else:
                    print("[PUMP    ] No Change")

                # ================= LOGIC =================
                should_log = False

                # ✔ Pump changed
                if prev_state != new_state:
                    should_log = True

                # ✔ Crop changed
                if current_crop != last_logged_crop:
                    should_log = True

                # 🔥 FINAL LOGGING
                if should_log:
                    log_ai(
                        current_crop,
                        moisture,
                        threshold,
                        "ON" if new_state == 1 else "OFF",
                        reason
                    )
                    last_logged_crop = current_crop

            # ================= MANUAL MODE =================
            elif current_mode == "MANUAL":

                print("[MANUAL MODE]")

                if last_pump_state == 1:
                    print("[PUMP STATUS] ON")
                elif last_pump_state == 0:
                    print("[PUMP STATUS] OFF")
                else:
                    print("[PUMP STATUS] Not initialized")

            # ================= IDLE =================
            else:
                print("[SYSTEM] Waiting for crop selection...")

            print("==================================================")

        except Exception as e:
            print(f"[ERROR] {e}")

        time.sleep(5)
        

@app.route('/set_crop', methods=['POST'])
def set_crop():
    global current_crop

    data = request.get_json()
    crop = data.get("crop")

    current_crop = crop

    print(f"[SYSTEM] Crop set to {crop} | Mode: {current_mode}")

    return {
        "crop": current_crop
    }






@app.route('/set_mode', methods=['POST'])
def set_mode():
    global current_mode, last_pump_state

    data = request.get_json()
    new_mode = data.get("mode")

    if new_mode not in ["AI", "MANUAL"]:
        return {"error": "Invalid mode"}, 400

    if new_mode == current_mode:
        return {"message": f"{new_mode} already active"}

    print(f"[MODE SWITCH] {current_mode} → {new_mode}")

    # 🔥 ALWAYS FORCE OFF
    writeFirebase(0)
    last_pump_state = 0

    print("[SAFETY] Pump turned OFF")

    # 🔹 Change mode
    current_mode = new_mode

    print(f"[MODE ACTIVE] {current_mode}")

    return {
        "message": f"{new_mode} mode activated",
        "current_mode": current_mode
    }



@app.route('/stop_ai', methods=['POST'])
def stop_ai():
    global current_mode, last_pump_state

    if current_mode != "AI":
        return {"message": "AI mode already inactive"}

    print("[AI MODE] Stopping AI → Switching to MANUAL")

    # 🔥 ALWAYS FORCE OFF
    writeFirebase(0)
    last_pump_state = 0

    print("[SAFETY] Pump turned OFF")

    current_mode = "MANUAL"

    return {
        "message": "AI stopped. Manual mode activated.",
        "current_mode": current_mode
    }




# ------------------ LANDING PAGE ------------------
@app.route('/', methods=['GET', 'POST'])
def landing():
    return redirect(url_for('login'))


# ------------------ LOGIN PAGE ------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    global name
    error = None

    if request.method == 'POST':
        username = request.form.get('username') or request.form.get('email')
        password = request.form.get('password')

        con = sqlite3.connect('mydatabase.db')
        cursor = con.cursor()
        cursor.execute("SELECT Name FROM Users WHERE Email=? AND password=?", (username, password))
        user = cursor.fetchone()

        if user:
            name = user[0]
            session['user'] = name
            session['email'] = username
            return redirect(url_for('home'))
        else:
            error = "Invalid username or password. Please try again."

    return render_template('login.html', error=error)

# ------------------ REGISTER PAGE ------------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    error = None
    success = None  # ✅ Add success variable

    if request.method == 'POST' and request.form.get('sub') == 'Submit':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        rpassword = request.form['rpassword']
        pet = request.form['pet']

        if password != rpassword:
            error = 'Passwords do not match.'
            return render_template('register.html', error=error)

        con = sqlite3.connect('mydatabase.db')
        cursor = con.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS Users (Date text, Name text, Email text, password text, pet text)")
        cursor.execute("SELECT Name FROM Users WHERE Email=?", (email,))
        existing_user = cursor.fetchone()

        if existing_user:
            error = "User already registered!"
            con.close()
            return render_template('register.html', error=error)

        now = datetime.now()
        dt_string = now.strftime("%d/%m/%Y %H:%M:%S")
        cursor.execute("INSERT INTO Users VALUES (?, ?, ?, ?, ?)", (dt_string, name, email, password, pet))
        con.commit()
        con.close()

        # ✅ Instead of redirecting immediately, show success first
        success = "✅ Account created successfully! Redirecting to login..."
        return render_template('register.html', success=success)

    return render_template('register.html', error=error)



# ------------------ FORGOT PASSWORD PAGE ------------------
# @app.route('/forgot-password', methods=['GET', 'POST'])
# def forgot():
#     error = None
#     success = None

#     if request.method == 'POST':
#         email = request.form.get('email')
#         pet = request.form.get('pet')

#         con = sqlite3.connect('mydatabase.db')
#         cursor = con.cursor()
#         cursor.execute("SELECT password FROM Users WHERE Email=? AND pet=?", (email, pet))
#         user = cursor.fetchone()
#         con.close()

#         if user:
#             success = f"✅ Your password is: {user[0]}"
#         else:
#             error = "❌ Invalid email or pet name. Please try again."

#     return render_template('forgot-password.html', error=error, success=success)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot():
    error = None
    success = None

    if request.method == 'POST':
        email = request.form.get('email')
        pet = request.form.get('pet')
        method = request.form.get('method')

        con = sqlite3.connect('mydatabase.db')
        cursor = con.cursor()

        # =========================
        # METHOD 1 → PET NAME
        # =========================
        if method == "pet":
            cursor.execute(
                "SELECT password FROM Users WHERE Email=? AND pet=?",
                (email, pet)
            )
            user = cursor.fetchone()

            if user:
                success = f"✅ Your password is: {user[0]}"
            else:
                error = "❌ Invalid email or pet name"

        # =========================
        # METHOD 2 → EMAIL
        # =========================
        elif method == "email":
            cursor.execute(
                "SELECT password FROM Users WHERE Email=?",
                (email,)
            )
            user = cursor.fetchone()

            if user:
                try:
                    send_password_email(email, user[0])  # no need to check return
                    success = "✅ Password sent to your email"
                except Exception as e:
                    print("Email Error:", e)
                    error = "❌ Failed to send email"
            else:
                error = "❌ Email not found"

        con.close()

    return render_template('forgot-password.html', error=error, success=success)


# ------------------ HOME PAGE ------------------
@app.route('/home')
def home():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('home.html', name=session['user'], active_page='home')


# ------------------ DASHBOARD PAGE ------------------
@app.route('/dashboard')
def dashboard():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('dashboard.html', name=session['user'], active_page='dashboard')


# ------------------ SENSOR PAGE ------------------
@app.route('/api/sensors')
def api_sensors():
    temp, humidity, moisture = readFirebase()

    temp = float(temp)
    humidity = float(humidity)
    moisture = float(moisture)

    wni = None
    threshold = None 
    if current_crop:
        wni, threshold = compute_wni(temp, humidity, moisture, current_crop)

    return {
        "temp": temp,
        "humidity": humidity,
        "moisture": moisture,
        "mode": current_mode,
        "crop": current_crop,
        "wni": round(wni, 2) if wni is not None else None,
        "threshold": threshold,
        "pump": last_pump_state
    }




# ------------------ IMAGE UPLOAD PAGE ------------------
@app.route('/image', methods=['GET', 'POST'])
def image():
    if request.method == 'POST':
        savepath = 'static/img/'
        f = request.files['doc']
        f.save(os.path.join(savepath, secure_filename('test.jpg')))
        return redirect(url_for('image_test'))
    return render_template('image.html', name=session.get('user'), active_page='image')



from flask import make_response, render_template

@app.route('/image_test')
def image_test():
    result, pesticide = predict()
    response = make_response(
        render_template('image_test.html', name=name, result=result, suggestion=pesticide)
    )
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, private'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    # 👇 This stops Chrome & Safari from restoring this page via bfcache
    response.headers['Cache-Control'] += ', no-transform'
    return response



# ------------------ AI MODE ------------------





# ------------------ MANUAL MODE ------------------


# ------------------ CONTROL MODE ------------------

@app.route('/control')
def control():
    if 'user' not in session:
        return redirect(url_for('login'))

    temp, humidity, moisture = readFirebase()

    return render_template(
        'control.html',
        name=session['user'],
        temp=temp,
        humidity=humidity,
        moisture=moisture,
        mode=current_mode,
        active_page='control'
    )

@app.route('/pump_control', methods=['POST'])
def pump_control():
    global current_mode, last_pump_state

    if current_mode == "AI":
        print("[BLOCKED] Cannot control pump in AI mode")
        return {"error": "AI mode active"}, 403

    data = request.get_json()
    state = int(data.get("pump"))

    writeFirebase(state)
    last_pump_state = state

    # 🔹 DB log
    log_manual("ON" if state == 1 else "OFF", session['user'])

    # 🔥 STRUCTURED LOG (NO COLORS)
    print("\n=========== MANUAL ACTION ===========")
    print(f"[TIME    ] {datetime.now().strftime('%H:%M:%S')}")
    print("[MODE    ] MANUAL")

    if state == 1:
        print("[ACTION  ] Pump ON")
    else:
        print("[ACTION  ] Pump OFF")

    print(f"[USER    ] {session.get('user')}")
    print("=====================================")

    return {"pump": state}



# ------------------ ANALYTICS PAGE ------------------
@app.route('/analytics')
def analytics():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('analytics.html', name=session['user'], active_page='analytics')


# ------------------ PROFILE PAGE ------------------
@app.route('/profile')
def profile():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('profile.html', name=session['user'], active_page='profile')

# ------------------ Language Selection PAGE ------------------
@app.route('/lang')
def lang():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('lang.html', name=session['user'], active_page='lang')




@app.route('/how_it_works')
def how_it_works():
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('how_it_works.html', name=session['user'], active_page='how_it_works', breadcrumb='Workflow')




# ------------------ LOGOUT ------------------
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ------------------ NO CACHE HEADERS ------------------
@app.after_request
def add_header(response):
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '-1'
    return response


@app.route('/api/mode')
def api_mode():
    return {
        "mode": current_mode
    }


def get_system_state():
    try:
        temp, humidity, moisture = readFirebase()
    except:
        temp, humidity, moisture = "--", "--", "--"

    return {
        "mode": current_mode,
        "moisture": moisture,
        "temperature": temp,
        "humidity": humidity,
        "pump": last_pump_state,
        "crop": current_crop
    }   

    
@app.route("/api/chat", methods=["POST"])
def chat_api():
    data = request.get_json()
    user_message = data.get("message", "").strip()

    if not user_message:
        return jsonify({"reply": "Please ask something."})

    system_state = get_system_state()

    system_prompt = f"""
You are Crescera AI Assistant.
You help farmers with smart irrigation and crop decisions.

Current system state:
- Mode: {system_state['mode']}
- Soil Moisture: {system_state['moisture']}%
- Temperature: {system_state['temperature']}°C
- Humidity: {system_state['humidity']}%
- Pump Status: {system_state['pump']}
- Crop: {system_state['crop'] or "Not selected"}

Rules:
- Be concise
- Give actionable advice
- Use simple farmer-friendly language
- Do NOT mention OpenAI or ChatGPT
"""

    try:
        response = client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message}
            ],
            temperature=0.4
        )

        reply = response.choices[0].message.content
        return jsonify({"reply": reply})

    except Exception as e:
        print("Chatbot error:", e)
        return jsonify({"reply": "AI assistant is temporarily unavailable."})

@app.route('/irrigation_history')
def irrigation_history():
    if 'user' not in session:
        return redirect(url_for('login'))

    # 🔹 Live sensor values
    try:
        temp, humidity, moisture = readFirebase()
    except:
        moisture = None

    # 🔹 Pump state
    pump_status = "ON" if last_pump_state == 1 else "OFF"

    # ===============================
    # 🔹 TABLE DATA (LIMITED FOR UI)
    # ===============================
    manual_records = get_manual_history_dict()
    ai_records = get_ai_history_dict()

    # ===============================
    # 🔹 KPI DATA (FULL DB - CORRECT)
    # ===============================
    from history import get_manual_history, get_ai_history

    manual_rows = get_manual_history()
    ai_rows = get_ai_history()

    today = datetime.now().strftime("%d-%m-%Y")

    manual_ops = sum(1 for r in manual_rows if r[0].startswith(today))
    ai_ops = sum(1 for r in ai_rows if r[0].startswith(today))
    total_ops = manual_ops + ai_ops

    manual_pct = int((manual_ops / total_ops) * 100) if total_ops else 0
    ai_pct = 100 - manual_pct

    # ===============================
    # 🔹 ACTIVITY OVERVIEW
    # ===============================
    summary = get_activity_summary()

    ai_today = summary["ai_today"]

    if ai_today == 0:
        ai_insight = "AI did not irrigate today. Manual control dominated."
    elif ai_ops > manual_ops:
        ai_insight = "AI handled most irrigation decisions today, optimizing water usage."
    else:
        ai_insight = "Manual intervention was higher today. Consider AI mode for efficiency."

    # ===============================
    # 🔹 CROP STATS (ALL TIME)
    # ===============================
    crop_stats = get_crop_irrigation_stats()

    crop_labels = list(crop_stats.keys())
    crop_on = [crop_stats[c]["on"] for c in crop_labels]
    crop_off = [crop_stats[c]["off"] for c in crop_labels]

    # ===============================
    # 🔹 CROP SELECTION (ALL TIME)
    # ===============================
    crop_selection = get_crop_selection_stats()

    crop_select_labels = list(crop_selection.keys())
    crop_select_counts = list(crop_selection.values())

    return render_template(
        'irrigation_history.html',

        # 🔹 Auth
        name=session['user'],
        active_page='irrigation_history',
        breadcrumb='Irrigation History',

        # 🔹 Tables (ALL TIME - LIMITED)
        manual_records=manual_records,
        ai_records=ai_records,

        # 🔹 KPI (TODAY)
        total_ops=total_ops,
        manual_ops=manual_ops,
        ai_ops=ai_ops,
        manual_pct=manual_pct,
        ai_pct=ai_pct,

        # 🔹 System Status
        current_mode=current_mode,
        current_crop=current_crop,
        current_moisture=moisture,
        pump_status=pump_status,

        # 🔹 Activity Overview (TODAY)
        last_irrigation=summary["last_irrigation"],
        last_mode=summary["last_mode"],
        runtime_today=summary["runtime_today"],
        ai_insight=ai_insight,
        ai_today=ai_today,

        # 🔹 Charts (ALL TIME)
        crop_labels=crop_labels,
        crop_on=crop_on,
        crop_off=crop_off,
        crop_select_labels=crop_select_labels,
        crop_select_counts=crop_select_counts
    )


def send_password_email(to_email, password):
    import smtplib
    from email.mime.text import MIMEText

    sender_email = "crescera.support@gmail.com"
    sender_password = "vzmypptznlvbsdvg"  # 👈 paste your 16-digit app password (NO spaces)

    subject = "Crescera Account Recovery"

    body = f"""
    🌱 Crescera Smart Farming System

    Dear User,

    We received a request to recover your account credentials.

    Your password is:

    🔐 {password}

    For your security, please do not share this password with anyone.

    If you did not request this, please ignore this email.

    Best regards,  
    Crescera Support Team  
    Smart Irrigation & Crop Intelligence
    """

    try:
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = sender_email
        msg['To'] = to_email

        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
            server.login(sender_email, sender_password)
            server.send_message(msg)

        print("✅ Email sent successfully to:", to_email)
        return True

    except Exception as e:
        print("❌ Email Error:", e)
        return False
    

    
# ------------------ RUN APP ------------------

import multiprocessing

def start_ai_thread():
    ai_thread = threading.Thread(target=auto_control_loop)
    ai_thread.daemon = True
    ai_thread.start()


if __name__ == '__main__':
    multiprocessing.freeze_support()

    start_ai_thread()

    app.run(
        host='127.0.0.1',
        port=5000,
        debug=True,
        threaded=True,
        use_reloader=False
    )

    
#if __name__ == '__main__':
 #  app.run(host='127.0.0.1', port=5000, debug=True, threaded=True)
   # app.run(host='0.0.0.0', port=5000, debug=True, threaded=True)
   #app.run(host='192.168.0.105', port=5000, debug=True, threaded=True)
   #app.run(host='0.0.0.0', port=5000, debug=True)


# ------------------ RUN APP ------------------
#if __name__ == '__main__':
   #app.run(host='192.168.0.105', port=5000, debug=True, threaded=True)

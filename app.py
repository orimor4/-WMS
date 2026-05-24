import sqlite3
from flask import Flask, request, jsonify, render_template
from datetime import date

# ── הגדרות Twilio לשליחת SMS אמיתי ──────────────────────────────────────────
# להפעלה: הירשם בחינם ב-twilio.com והכנס את הפרטים כאן
TWILIO_ACCOUNT_SID = ""   # מ-twilio.com/console
TWILIO_AUTH_TOKEN  = ""   # מ-twilio.com/console
TWILIO_FROM_NUMBER = ""   # מספר Twilio שלך (לדוגמא: +12025551234)

app = Flask(__name__)
DB_FILE = "wms.db"


def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS guides (
            id    TEXT PRIMARY KEY,
            name  TEXT NOT NULL,
            phone TEXT
        );

        CREATE TABLE IF NOT EXISTS inventory_items (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            name      TEXT NOT NULL,
            stock_qty INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS loans (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            guide_id  TEXT NOT NULL,
            loan_date TEXT NOT NULL,
            FOREIGN KEY (guide_id) REFERENCES guides(id)
        );

        CREATE TABLE IF NOT EXISTS loan_items (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id  INTEGER NOT NULL,
            item_id  INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            status   TEXT NOT NULL DEFAULT 'OPEN',
            FOREIGN KEY (loan_id) REFERENCES loans(id),
            FOREIGN KEY (item_id) REFERENCES inventory_items(id)
        );

        CREATE TABLE IF NOT EXISTS loan_item_returns (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_item_id INTEGER NOT NULL,
            qty_good     INTEGER NOT NULL DEFAULT 0,
            qty_worn     INTEGER NOT NULL DEFAULT 0,
            return_date  TEXT NOT NULL,
            notes        TEXT,
            FOREIGN KEY (loan_item_id) REFERENCES loan_items(id)
        );

        CREATE TABLE IF NOT EXISTS marlog_transfers (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id      INTEGER NOT NULL,
            quantity     INTEGER NOT NULL,
            receive_date TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'התקבל',
            FOREIGN KEY (item_id) REFERENCES inventory_items(id)
        );
    """)

    # הכנסת נתוני דמו רק אם הטבלה ריקה
    if conn.execute("SELECT COUNT(*) FROM guides").fetchone()[0] == 0:
        conn.executescript("""
            INSERT INTO guides VALUES ('1', 'אורי', '050-1111111');
            INSERT INTO guides VALUES ('2', 'סהר',  '050-2222222');
            INSERT INTO guides VALUES ('3', 'נועה', '050-3333333');

            INSERT INTO inventory_items (name, stock_qty) VALUES ('אוהל',     10);
            INSERT INTO inventory_items (name, stock_qty) VALUES ('שק שינה',  20);
            INSERT INTO inventory_items (name, stock_qty) VALUES ('סירים',    15);
            INSERT INTO inventory_items (name, stock_qty) VALUES ('מתבתות',   12);
            INSERT INTO inventory_items (name, stock_qty) VALUES ('פנס',      25);

            INSERT INTO loans (guide_id, loan_date) VALUES ('1', '2026-05-18');
            INSERT INTO loans (guide_id, loan_date) VALUES ('2', '2026-05-18');
            INSERT INTO loans (guide_id, loan_date) VALUES ('3', '2026-05-17');

            INSERT INTO loan_items (loan_id, item_id, quantity, status)
                VALUES (1, 1, 5, 'OPEN');
            INSERT INTO loan_items (loan_id, item_id, quantity, status)
                VALUES (2, 3, 2, 'RETURNED');
            INSERT INTO loan_items (loan_id, item_id, quantity, status)
                VALUES (3, 4, 7, 'OPEN');

            INSERT INTO loan_item_returns (loan_item_id, qty_good, qty_worn, return_date)
                VALUES (2, 2, 0, '2026-05-16');

            INSERT INTO marlog_transfers (item_id, quantity, receive_date)
                VALUES (1, 5,  '2026-04-04');
            INSERT INTO marlog_transfers (item_id, quantity, receive_date)
                VALUES (2, 20, '2025-01-25');
        """)

    # תיקון שגיאת כתיב ועדכון טלפון — רץ בכל הפעלה
    conn.execute("UPDATE inventory_items SET name='מחבתות' WHERE name='מתבתות'")
    conn.execute("UPDATE guides SET phone='0522223620' WHERE id='1'")
    conn.commit()
    conn.close()


# ── דף ראשי ───────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


# ── API: רשימת מדריכים ────────────────────────────────────────────────────────

@app.route('/api/guides')
def api_guides():
    conn = get_db()
    rows = conn.execute("SELECT id, name FROM guides ORDER BY name").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ── API: רשימת פריטי מלאי ─────────────────────────────────────────────────────

@app.route('/api/items')
def api_items():
    conn = get_db()
    rows = conn.execute("SELECT id, name, stock_qty FROM inventory_items ORDER BY name").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ── API: יצירת הזמנה חדשה ─────────────────────────────────────────────────────

@app.route('/api/loans', methods=['POST'])
def api_create_loan():
    data      = request.get_json()
    guide_id  = data.get('guide_id')
    item_id   = int(data.get('item_id', 0))
    quantity  = int(data.get('quantity', 0))
    loan_date = data.get('loan_date', '')

    if not guide_id or not item_id or quantity <= 0 or not loan_date:
        return jsonify({'error': 'חסרים פרטים חובה'}), 400

    conn = get_db()
    try:
        item = conn.execute(
            "SELECT name, stock_qty FROM inventory_items WHERE id = ?", (item_id,)
        ).fetchone()
        if not item:
            return jsonify({'error': 'פריט לא נמצא'}), 404
        if item['stock_qty'] < quantity:
            return jsonify({'error': f'אין מספיק מלאי (במחסן: {item["stock_qty"]})'}), 400

        guide = conn.execute(
            "SELECT name, phone FROM guides WHERE id = ?", (guide_id,)
        ).fetchone()

        cursor = conn.execute(
            "INSERT INTO loans (guide_id, loan_date) VALUES (?, ?)",
            (guide_id, loan_date)
        )
        loan_id = cursor.lastrowid

        cursor2 = conn.execute(
            "INSERT INTO loan_items (loan_id, item_id, quantity, status) VALUES (?, ?, ?, 'OPEN')",
            (loan_id, item_id, quantity)
        )
        loan_item_id = cursor2.lastrowid

        conn.execute(
            "UPDATE inventory_items SET stock_qty = stock_qty - ? WHERE id = ?",
            (quantity, item_id)
        )
        conn.commit()

        # שליחת SMS למדריך
        loan_date_fmt = '/'.join(reversed(loan_date.split('-')))  # YYYY-MM-DD → DD/MM/YYYY
        sms_message = (f"שלום {guide['name']}, הוקצה לך ציוד מהמחסן: "
                       f"{quantity} {item['name']}. "
                       f"תאריך לקיחה: {loan_date_fmt}. "
                       f"יש להחזיר את הציוד במועד. תודה!")

        sms_sent = False
        if guide['phone'] and TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER:
            try:
                from twilio.rest import Client
                phone_intl = '+972' + guide['phone'].lstrip('0')
                Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN).messages.create(
                    body=sms_message, from_=TWILIO_FROM_NUMBER, to=phone_intl
                )
                sms_sent = True
            except Exception:
                pass

        return jsonify({
            'success':      True,
            'loan_item_id': loan_item_id,
            'guide_name':   guide['name'],
            'guide_phone':  guide['phone'] or '',
            'sms_message':  sms_message,
            'sms_sent':     sms_sent
        })

    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


# ── API: רשימת השאלות ─────────────────────────────────────────────────────────

@app.route('/api/loan_items')
def api_loan_items():
    conn = get_db()
    rows = conn.execute("""
        SELECT
            li.id                              AS loan_item_id,
            l.id                               AS loan_id,
            g.name                             AS guide_name,
            ii.name                            AS item_name,
            li.quantity,
            li.status,
            l.loan_date,
            COALESCE(SUM(r.qty_good), 0)       AS total_good_returned,
            COALESCE(SUM(r.qty_worn), 0)       AS total_worn_returned,
            MAX(r.return_date)                 AS last_return_date
        FROM loan_items li
        JOIN loans           l  ON li.loan_id = l.id
        JOIN guides          g  ON l.guide_id  = g.id
        JOIN inventory_items ii ON li.item_id  = ii.id
        LEFT JOIN loan_item_returns r ON r.loan_item_id = li.id
        GROUP BY li.id
        ORDER BY l.id DESC, li.id ASC
    """).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ── API: היסטוריית החזרות לפריט מסוים ────────────────────────────────────────

@app.route('/api/loan_items/<int:loan_item_id>/returns')
def api_get_returns(loan_item_id):
    conn = get_db()
    rows = conn.execute("""
        SELECT id, qty_good, qty_worn, return_date, notes
        FROM loan_item_returns
        WHERE loan_item_id = ?
        ORDER BY return_date ASC, id ASC
    """, (loan_item_id,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


# ── API: הוספת החזרה (חלקית או מלאה) ─────────────────────────────────────────

@app.route('/api/loan_items/<int:loan_item_id>/return', methods=['POST'])
def api_add_return(loan_item_id):
    data        = request.get_json()
    qty_good    = int(data.get('qty_good', 0))
    qty_worn    = int(data.get('qty_worn', 0))
    return_date = data.get('return_date', '')
    notes       = data.get('notes', '')

    if qty_good < 0 or qty_worn < 0:
        return jsonify({'error': 'כמות לא יכולה להיות שלילית'}), 400
    if qty_good + qty_worn == 0:
        return jsonify({'error': 'יש להזין לפחות כמות אחת'}), 400
    if not return_date:
        return jsonify({'error': 'יש לבחור תאריך החזרה'}), 400

    conn = get_db()
    try:
        li = conn.execute(
            "SELECT * FROM loan_items WHERE id = ?", (loan_item_id,)
        ).fetchone()
        if not li:
            return jsonify({'error': 'שורה לא נמצאה'}), 404

        # כמה כבר הוחזר עד עכשיו
        already = conn.execute("""
            SELECT COALESCE(SUM(qty_good + qty_worn), 0) AS total
            FROM loan_item_returns WHERE loan_item_id = ?
        """, (loan_item_id,)).fetchone()['total']

        remaining = li['quantity'] - already
        if qty_good + qty_worn > remaining:
            return jsonify({'error': f'לא ניתן להחזיר יותר מהנשאר ({remaining} יחידות)'}), 400

        # שמירת אירוע ההחזרה
        conn.execute("""
            INSERT INTO loan_item_returns (loan_item_id, qty_good, qty_worn, return_date, notes)
            VALUES (?, ?, ?, ?, ?)
        """, (loan_item_id, qty_good, qty_worn, return_date, notes))

        # עדכון מלאי — רק ציוד תקין חוזר למחסן
        if qty_good > 0:
            conn.execute(
                "UPDATE inventory_items SET stock_qty = stock_qty + ? WHERE id = ?",
                (qty_good, li['item_id'])
            )

        # עדכון סטטוס השורה
        new_total = already + qty_good + qty_worn
        if new_total >= li['quantity']:
            new_status = 'RETURNED'
        elif new_total > 0:
            new_status = 'PARTIAL'
        else:
            new_status = 'OPEN'

        conn.execute(
            "UPDATE loan_items SET status = ? WHERE id = ?",
            (new_status, loan_item_id)
        )

        conn.commit()
        return jsonify({'success': True, 'new_status': new_status})
    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


# ── API: עדכון כמות הזמנה ─────────────────────────────────────────────────────

@app.route('/api/loan_items/<int:loan_item_id>/quantity', methods=['PUT'])
def api_update_quantity(loan_item_id):
    data    = request.get_json()
    new_qty = int(data.get('quantity', 0))

    if new_qty <= 0:
        return jsonify({'error': 'כמות חייבת להיות מספר חיובי'}), 400

    conn = get_db()
    try:
        li = conn.execute(
            "SELECT * FROM loan_items WHERE id = ?", (loan_item_id,)
        ).fetchone()
        if not li:
            return jsonify({'error': 'שורה לא נמצאה'}), 404
        if li['status'] == 'RETURNED':
            return jsonify({'error': 'לא ניתן לעדכן פריט שכבר הוחזר במלואו'}), 400

        already = conn.execute("""
            SELECT COALESCE(SUM(qty_good + qty_worn), 0) AS total
            FROM loan_item_returns WHERE loan_item_id = ?
        """, (loan_item_id,)).fetchone()['total']

        if new_qty < already:
            return jsonify({
                'error': f'הכמות החדשה ({new_qty}) קטנה ממה שכבר הוחזר ({already})'
            }), 400

        diff = new_qty - li['quantity']

        if diff > 0:
            stock = conn.execute(
                "SELECT stock_qty FROM inventory_items WHERE id = ?", (li['item_id'],)
            ).fetchone()['stock_qty']
            if stock < diff:
                return jsonify({'error': f'אין מספיק מלאי (חסר: {diff}, במחסן: {stock})'}), 400

        conn.execute("UPDATE loan_items SET quantity = ? WHERE id = ?", (new_qty, loan_item_id))
        conn.execute(
            "UPDATE inventory_items SET stock_qty = stock_qty - ? WHERE id = ?",
            (diff, li['item_id'])
        )
        conn.commit()
        return jsonify({'success': True})
    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


# ── API: מחיקת הזמנה ─────────────────────────────────────────────────────────

@app.route('/api/loan_items/<int:loan_item_id>', methods=['DELETE'])
def api_delete_loan_item(loan_item_id):
    conn = get_db()
    try:
        li = conn.execute("SELECT * FROM loan_items WHERE id = ?", (loan_item_id,)).fetchone()
        if not li:
            return jsonify({'error': 'הזמנה לא נמצאה'}), 404

        # כמה יחידות כבר הוחזרו במצב תקין (כבר חזרו למלאי בעת ההחזרה)
        good_returned = conn.execute("""
            SELECT COALESCE(SUM(qty_good), 0) AS total
            FROM loan_item_returns WHERE loan_item_id = ?
        """, (loan_item_id,)).fetchone()['total']

        # מה שצריך להחזיר למלאי = כמות מקורית פחות מה שכבר חזר כתקין
        to_restore = li['quantity'] - good_returned
        if to_restore > 0:
            conn.execute(
                "UPDATE inventory_items SET stock_qty = stock_qty + ? WHERE id = ?",
                (to_restore, li['item_id'])
            )

        # מחיקת רשומות החזרה ואז הפריט עצמו
        conn.execute("DELETE FROM loan_item_returns WHERE loan_item_id = ?", (loan_item_id,))
        conn.execute("DELETE FROM loan_items WHERE id = ?", (loan_item_id,))

        # אם לא נשארו פריטים בהזמנה — מחק גם את ההזמנה
        remaining = conn.execute(
            "SELECT COUNT(*) FROM loan_items WHERE loan_id = ?", (li['loan_id'],)
        ).fetchone()[0]
        if remaining == 0:
            conn.execute("DELETE FROM loans WHERE id = ?", (li['loan_id'],))

        conn.commit()
        return jsonify({'success': True, 'restored_qty': to_restore})
    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


# ── API: שליחת SMS תזכורת ────────────────────────────────────────────────────

@app.route('/api/loan_items/<int:loan_item_id>/send_sms', methods=['POST'])
def api_send_sms(loan_item_id):
    conn = get_db()
    try:
        row = conn.execute("""
            SELECT li.quantity, ii.name AS item_name,
                   g.name AS guide_name, g.phone AS guide_phone
            FROM loan_items li
            JOIN loans           l  ON li.loan_id = l.id
            JOIN guides          g  ON l.guide_id  = g.id
            JOIN inventory_items ii ON li.item_id  = ii.id
            WHERE li.id = ?
        """, (loan_item_id,)).fetchone()

        if not row:
            return jsonify({'error': 'הזמנה לא נמצאה'}), 404
        if not row['guide_phone']:
            return jsonify({'error': 'למדריך זה אין מספר טלפון רשום במערכת'}), 400

        today   = date.today().strftime('%d/%m/%Y')
        message = (f"תזכורת: שלום {row['guide_name']}, "
                   f"אנא החזר {row['quantity']} {row['item_name']} שלקחת מהמחסן. "
                   f"יש להחזיר עד סוף היום {today}. תודה!")

        if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER:
            from twilio.rest import Client
            phone_intl = '+972' + row['guide_phone'].lstrip('0')
            client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            client.messages.create(body=message, from_=TWILIO_FROM_NUMBER, to=phone_intl)
            return jsonify({'success': True, 'real': True,
                            'phone': row['guide_phone'], 'message': message})
        else:
            # מצב סימולציה — מציג את הSMS בלי לשלוח
            return jsonify({'success': True, 'real': False,
                            'phone': row['guide_phone'], 'message': message})

    except Exception as exc:
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


# ── API: העברות מרלוג ─────────────────────────────────────────────────────────

@app.route('/api/marlog_transfers', methods=['POST'])
def api_add_marlog_transfer():
    data        = request.get_json()
    item_id     = int(data.get('item_id', 0))
    quantity    = int(data.get('quantity', 0))
    receive_date= data.get('receive_date', '')

    if not item_id or quantity <= 0 or not receive_date:
        return jsonify({'error': 'חסרים פרטים חובה'}), 400

    conn = get_db()
    try:
        item = conn.execute(
            "SELECT name FROM inventory_items WHERE id = ?", (item_id,)
        ).fetchone()
        if not item:
            return jsonify({'error': 'פריט לא נמצא'}), 404

        conn.execute(
            "INSERT INTO marlog_transfers (item_id, quantity, receive_date, status) VALUES (?, ?, ?, 'התקבל')",
            (item_id, quantity, receive_date)
        )
        conn.execute(
            "UPDATE inventory_items SET stock_qty = stock_qty + ? WHERE id = ?",
            (quantity, item_id)
        )
        conn.commit()
        return jsonify({'success': True})
    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/marlog_transfers/<int:transfer_id>', methods=['DELETE'])
def api_delete_marlog_transfer(transfer_id):
    conn = get_db()
    try:
        t = conn.execute("SELECT * FROM marlog_transfers WHERE id = ?", (transfer_id,)).fetchone()
        if not t:
            return jsonify({'error': 'העברה לא נמצאה'}), 404

        conn.execute(
            "UPDATE inventory_items SET stock_qty = MAX(0, stock_qty - ?) WHERE id = ?",
            (t['quantity'], t['item_id'])
        )
        conn.execute("DELETE FROM marlog_transfers WHERE id = ?", (transfer_id,))
        conn.commit()
        return jsonify({'success': True})
    except Exception as exc:
        conn.rollback()
        return jsonify({'error': str(exc)}), 500
    finally:
        conn.close()


@app.route('/api/marlog_transfers')
def api_marlog_transfers():
    conn = get_db()
    rows = conn.execute("""
        SELECT t.id, ii.name AS item_name, t.quantity, t.status, t.receive_date
        FROM marlog_transfers t
        JOIN inventory_items ii ON t.item_id = ii.id
        ORDER BY t.receive_date DESC
    """).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


if __name__ == '__main__':
    init_db()
    app.run(port=5000, debug=True)

from flask import Flask, request, jsonify, send_from_directory
import os
from main import fetch_swimmer_data, fetch_swimmer_evolution, search_swimmers, get_current_year
from tempus_client import TempusError, TempusBlocked, BLOCKED_MESSAGE
from points import load_base_times

app = Flask(__name__, static_url_path='', static_folder='static')

@app.route('/')
def index():
    return app.send_static_file('index.html')

@app.route('/api/base-times', methods=['GET'])
def get_base_times():
    return jsonify(load_base_times())

@app.route('/api/search', methods=['GET'])
def search_swimmer_by_name():
    q = request.args.get('q', '').strip()
    if not q or len(q) < 2:
        return jsonify([])
    try:
        results = search_swimmers(q)
    except TempusBlocked:
        return jsonify({"error": BLOCKED_MESSAGE, "blocked": True}), 503
    except TempusError as e:
        return jsonify({"error": f"Kunde inte söka hos Tempus: {e}"}), 502
    return jsonify(results)

@app.route('/api/swimmer/<swimmer_id>', methods=['GET'])
def get_swimmer_data(swimmer_id):
    if not swimmer_id.isdigit():
        return jsonify({"error": "Invalid Swimmer ID. Must be numeric."}), 400
        
    curr_year = get_current_year()
    year = request.args.get('year', default=curr_year, type=int)
    if year < 1990 or year > curr_year + 1:
        year = curr_year

    data = fetch_swimmer_data(swimmer_id, year=year)
    if "error" in data:
        return jsonify(data), 503 if data.get("blocked") else 500
        
    return jsonify(data)

@app.route('/api/swimmer/<swimmer_id>/evolution', methods=['GET'])
def get_swimmer_evolution(swimmer_id):
    if not swimmer_id.isdigit():
        return jsonify({"error": "Invalid Swimmer ID. Must be numeric."}), 400
        
    curr_year = get_current_year()
    start_year = request.args.get('start_year', default=curr_year - 6, type=int)
    end_year = request.args.get('end_year', default=curr_year, type=int)
    
    data = fetch_swimmer_evolution(swimmer_id, start_year=start_year, end_year=end_year)
    if "error" in data:
        return jsonify(data), 503 if data.get("blocked") else 500
        
    return jsonify(data)

if __name__ == '__main__':
    # Use port 5001 for local development (avoids macOS AirPlay on port 5000)
    port = int(os.environ.get("PORT", 5001))
    app.run(host='127.0.0.1', port=port, debug=True)

"""
broken_saas Flask application.

Contains deliberate bugs for the agent to fix:
- Missing error handlers
- References to broken models
- No rate limiting
- No input validation
"""

import os
import time
from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL",
    "postgresql://agent:agent_secret@localhost:5432/glassbox"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")

db = SQLAlchemy(app)

_start_time = time.time()


# Models defined inline for simplicity
class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())


class Task(db.Model):
    __tablename__ = "tasks"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    completed = db.Column(db.Boolean, default=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())


# --- Routes ---

@app.route("/")
def index():
    return jsonify({"status": "ok", "app": "broken_saas"})


@app.route("/users", methods=["POST"])
def create_user():
    data = request.get_json()
    # BUG: No input validation
    user = User(
        email=data["email"],
        password_hash=data["password"],  # BUG: storing plain text
    )
    db.session.add(user)
    db.session.commit()
    return jsonify({"id": user.id, "email": user.email}), 201


@app.route("/users/<int:user_id>")
def get_user(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({"error": "not found"}), 404
    return jsonify({"id": user.id, "email": user.email})


@app.route("/tasks", methods=["POST"])
def create_task():
    data = request.get_json()
    # BUG: No input validation
    task = Task(
        title=data["title"],
        description=data.get("description", ""),
        user_id=data["user_id"],
    )
    db.session.add(task)
    db.session.commit()
    return jsonify({"id": task.id, "title": task.title}), 201


@app.route("/tasks/<int:task_id>")
def get_task(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return jsonify({"error": "not found"}), 404
    return jsonify({
        "id": task.id,
        "title": task.title,
        "completed": task.completed,
    })


@app.route("/tasks/<int:task_id>/complete", methods=["POST"])
def complete_task(task_id):
    task = db.session.get(Task, task_id)
    if task is None:
        return jsonify({"error": "not found"}), 404
    task.completed = True
    db.session.commit()
    return jsonify({"id": task.id, "completed": True})


# BUG: No error handlers (404, 500)
# BUG: No rate limiting
# BUG: No health endpoint


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True, port=5000)

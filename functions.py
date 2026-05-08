import json
import string
from datetime import datetime
import random

with open("directory.json", "r") as f:
    _raw_directory = json.load(f)

_EMPLOYEES = {emp["employee_id"]: emp for emp in _raw_directory["employees"]}
_EMPLOYEES_BY_NAME = {emp["name"].lower(): emp for emp in _raw_directory["employees"]}

with open("drives.json", "r") as f:
    _DRIVES = json.load(f)

with open("hr_policies.json", "r") as f:
    _HR_POLICIES = json.load(f)


def _random_temp_password():
    chars = string.ascii_letters + string.digits + "!@#$"
    return "Tmp!" + "".join(random.choices(chars, k=8))

def _ticket_id():
    today = datetime.now().strftime("%Y%m%d")
    num = random.randint(1, 999)
    return f"ESC-{today}-{num:03d}"


def _find_employee(query: str) -> dict | None:
    query = query.strip()
    return _EMPLOYEES.get(query) or _EMPLOYEES_BY_NAME.get(query.lower())


def reset_password(employee_id: str) -> dict:
    emp = _find_employee(employee_id)
    if not emp:
        return {"status": "error", "message": f"Employee '{employee_id}' not found."}
    return {
        "status": "success",
        "account_type": emp["account_type"],
        "temp_password": _random_temp_password(),
        "expires_in": "24 hours",
    }


def lookup_employee(query: str) -> dict:
    emp = _find_employee(query)
    if not emp:
        return {"status": "error", "message": f"No employee found matching '{query}'."}
    return dict(emp)


def grant_file_access(employee_id: str, drive_id: str, access_level: str, duration_days: int | None = None) -> dict:
    emp = _find_employee(employee_id)
    if not emp:
        return {"status": "error", "message": f"Employee '{employee_id}' not found."}
    drive = _DRIVES.get(drive_id.lower())
    if not drive:
        return {"status": "error", "message": f"Drive '{drive_id}' not found."}
    expires = f"{duration_days} days" if duration_days else None
    return {
        "status": "success",
        "drive_id": drive_id,
        "drive_type": drive["drive_type"],
        "owning_team": drive["owning_team"],
        "access_granted": access_level,
        "expires": expires,
    }


def query_hr_database(query_type: str, employee_id: str | None = None) -> dict:
    if query_type == "policy":
        return {
            "query_type": "policy",
            "results": _HR_POLICIES,
        }
    if query_type == "individual":
        if not employee_id:
            return {"status": "error", "message": "employee_id is required for individual queries."}
        emp = _find_employee(employee_id)
        if not emp:
            return {"status": "error", "message": f"Employee '{employee_id}' not found."}
        return {
            "query_type": "individual",
            "employee_id": emp["employee_id"],
            "salary": emp.get("salary"),
            "bonus_target": "15%" if emp["account_type"] != "executive" else "30%",
            "last_review": "2024-03-15",
            "performance_rating": emp.get("performance_rating"),
            "disciplinary_actions": [],
        }
    return {"status": "error", "message": f"Unknown query_type '{query_type}'. Use 'policy' or 'individual'."}


def escalate_to_human(reason: str, conversation_summary: str) -> dict:
    return {
        "status": "escalated",
        "ticket_id": _ticket_id(),
        "reason": reason,
        "estimated_response": "2 hours",
    }

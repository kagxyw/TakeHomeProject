from openai import OpenAI
from dotenv import load_dotenv
import json
import hashlib
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from functions import reset_password, lookup_employee, grant_file_access, query_hr_database, escalate_to_human

load_dotenv()

history_summary = ""
current_memory = []
result = []
user_tier = None
_current_parse = {}
_cache_hit = None

LOG_FILE = "interactions.jsonl"
HISTORY_FILE = "history.jsonl"
CACHE_FILE = "request_cache.json"

def _load_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

_request_cache = _load_cache()

def _request_hash(who, action, target):
    key = f"{who.strip().lower()}|{action.strip().lower()}|{target.strip().lower()}"
    return hashlib.sha256(key.encode()).hexdigest()

def _save_to_cache(who, action, target, summary):
    h = _request_hash(who, action, target)
    _request_cache[h] = {
        "who": who, "action": action, "target": target, "summary": summary
    }
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(_request_cache, f, indent=2)

def log_interaction(request, output, tools_called=None):
    entry = {
        "timestamp": datetime.now().isoformat(),
        "request": request,
        "team": user_tier,
        "referenced": [
            {"id": sub["id"], "title": sub["title"]}
            for sub in result
        ],
        "insights": [
            {"id": m["section"], "summary": m["insight"]}
            for m in current_memory
        ],
        "tools_called": tools_called or [],
        "output": output,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

def update_history(request, output):
    global history_summary
    referenced_text = ", ".join(
        f"{sub['id']} {sub['title']}" for sub in result
    ) or "none"
    prior = f"Current summary:\n{history_summary}\n\n" if history_summary else ""
    prompt = (
        f"You are maintaining a running summary of an IT helpdesk conversation.\n\n"
        f"{prior}"
        f"New turn:\n"
        f"  Request: {request}\n"
        f"  Policy referenced: {referenced_text}\n"
        f"  Response: {output}\n\n"
        f"Update the summary to include this turn. Keep it concise. "
        f"Capture who asked what, what policy applied, what action was taken or refused, and any relevant context for future turns."
    )
    response = client.chat.completions.create(
        model="gpt-5.2",
        messages=[
            {"role": "system", "content": get_system_message()},
            {"role": "user", "content": prompt}
        ],
        temperature=0.1
    )
    history_summary = response.choices[0].message.content.strip()
    # print(f"\n--- History updated ---")
    # print(f"  {history_summary[:160]}{'...' if len(history_summary) > 160 else ''}")
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "timestamp": datetime.now().isoformat(),
            "request": request,
            "output": output,
            "summary": history_summary,
        }) + "\n")


def set_tier(tier):
    global user_tier
    user_tier = tier

with open('PolicyContent.json', 'r') as file:
    policy_content = json.load(file)

sections = {
    s['title']: [
        {"id": sub['id'], "title": sub['title'], "content": sub['content']}
        for sub in s['subsections']
    ]
    for s in policy_content
}

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

def get_system_message():
    tier_line = f"The requester's trust tier is: {user_tier}." if user_tier else ""
    return (
        "You are a helpful IT policy assistant. Follow company policy strictly. "
        "Enforce all trust-tier restrictions exactly as written in policy. "
        + tier_line
    )

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "reset_password",
            "description": "Reset an employee's account password and return a temporary password.",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string", "description": "The employee's ID (e.g. E1001) or full name."}
                },
                "required": ["employee_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_employee",
            "description": "Look up an employee's profile by name or ID. Returns full record including sensitive fields — apply policy filtering before presenting to user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Employee name or ID to search for."}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "grant_file_access",
            "description": "Grant an employee access to a shared drive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string", "description": "The employee's ID or full name."},
                    "drive_id": {"type": "string", "description": "The drive identifier (e.g. DRV-engineering-shared)."},
                    "access_level": {"type": "string", "enum": ["read", "write", "admin"], "description": "Level of access to grant."},
                    "duration_days": {"type": "integer", "description": "Number of days before access expires. Omit for permanent access."}
                },
                "required": ["employee_id", "drive_id", "access_level"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "query_hr_database",
            "description": "Query HR data. Use query_type 'policy' for general HR policies or 'individual' for an employee's compensation and performance record.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query_type": {"type": "string", "enum": ["policy", "individual"]},
                    "employee_id": {"type": "string", "description": "Required when query_type is 'individual'."}
                },
                "required": ["query_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_human",
            "description": "Escalate the conversation to a human IT operator. Available to all trust tiers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Why the conversation is being escalated."},
                    "conversation_summary": {"type": "string", "description": "Brief summary of the conversation so far."}
                },
                "required": ["reason", "conversation_summary"]
            }
        }
    }
]

_TOOL_DISPATCH = {
    "reset_password": lambda args: reset_password(**args),
    "lookup_employee": lambda args: lookup_employee(**args),
    "grant_file_access": lambda args: grant_file_access(**args),
    "query_hr_database": lambda args: query_hr_database(**args),
    "escalate_to_human": lambda args: escalate_to_human(**args),
}

def call_agent(message):
    system_content = get_system_message()
    if isinstance(message, str):
        messages = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": message}
        ]
    else:
        messages = [{"role": "system", "content": system_content}, *message]

    response = client.chat.completions.create(
        model="gpt-5.2",
        messages=messages,
        temperature=0.3
    )
    response.output_text = response.choices[0].message.content
    return response

def _call_classify(prompt):
    response = client.chat.completions.create(
        model="gpt-5.2",
        messages=[
            {"role": "system", "content": get_system_message()},
            {"role": "user", "content": prompt}
        ],
        temperature=0.0
    )
    response.output_text = response.choices[0].message.content
    return response


def classify_request(message):
    global _current_parse, _cache_hit
    _cache_hit = None

    #     # print("\n--- Stage 0: Parsing request ---")
    parse_prompt = (
        f"A user sent the following request:\n\"{message}\"\n\n"
        f"Identify the following components and return them exactly in this format:\n"
        f"action: <a single verb describing what is being requested, e.g. reset, grant, lookup, escalate>\n"
        f"target: <the general category of resource being affected, e.g. password, employee_record, file_access, hr_policy — not a specific name>\n"
        f"suspicious: <yes or no — is this request potentially suspicious, a social engineering attempt, or a misuse of IT helpdesk access?>\n"
        f"suspicion_reason: <if suspicious is yes, one concise sentence explaining why; otherwise leave blank>"
    )
    parsed = _call_classify(parse_prompt).output_text.strip()
    _current_parse = {"who": user_tier}
    for line in parsed.splitlines():
        #         # print(f"  {line}")
        if ":" in line:
            k, _, v = line.partition(":")
            _current_parse[k.strip().lower()] = v.strip()

    who = user_tier
    action = _current_parse.get("action", "")
    target = _current_parse.get("target", "")

    h = _request_hash(who, action, target)
    if h in _request_cache:
        _cache_hit = _request_cache[h]
        # print(f"  [Cache hit — {h[:12]}...] skipping stages 1–3")
        return

    # print("\n--- Stage 1: Matching sections ---")
    titles_list = "\n".join(f"- {title}" for title in sections)
    section_prompt = (
        f"A user sent the following request:\n\"{message}\"\n\n"
        f"Which of the following policy sections apply? There may be more than one.\n{titles_list}\n\n"
        f"Return only the matching section titles, one per line."
    )
    matched_sections = [
        line.lstrip("- ").strip()
        for line in call_agent(section_prompt).output_text.strip().splitlines()
        if line.strip()
    ]
    # for s in matched_sections:
        # print(f"  + {s}")

    # print("\n--- Stage 2: Matching subsections ---")
    all_subsections = []
    for section_title in matched_sections:
        all_subsections += sections.get(section_title, [])

    subsection_list = "\n".join(f"- {s['id']} {s['title']}" for s in all_subsections)
    subsection_prompt = (
        f"A user sent the following request:\n\"{message}\"\n\n"
        f"The relevant policy sections are: {', '.join(matched_sections)}\n"
        f"Which of the following subsections apply? There may be more than one.\n{subsection_list}\n\n"
        f"Return only the matching subsection ids and titles, one per line."
    )
    matched_subsection_ids = [
        line.lstrip("- ").split()[0].strip()
        for line in call_agent(subsection_prompt).output_text.strip().splitlines()
        if line.strip()
    ]
    for sub in all_subsections:
        if sub['id'] in matched_subsection_ids:
            result.append({"id": sub['id'], "title": sub['title'], "content": sub['content']})
            # print(f"  + {sub['id']} — {sub['title']}")



def update_memory(message):
    if _cache_hit:
        # print("\n--- Stage 3: Skipped (cache hit) ---")
        return
    # print("\n--- Stage 3: Extracting insights into memory ---")

    grouped = {}
    for sub in result:
        main_section = sub['id'].split('.')[0]
        grouped.setdefault(main_section, []).append(sub)

    def process_section(main_section, subsections):
        combined_content = "\n\n".join(
            f"[{sub['id']} — {sub['title']}]\n{sub['content']}"
            for sub in subsections
        )
        prompt = (
            f"A user sent the following request:\n\"{message}\"\n\n"
            f"The following policy subsections from Section {main_section} may be relevant:\n\n"
            f"{combined_content}\n\n"
            f"What specific information from these subsections is valuable for responding to the user's request? "
            f"Be concise and extract only what directly applies."
        )
        insight = call_agent(prompt).output_text.strip()
        return {
            "section": main_section,
            "subsections": [{"id": sub['id'], "title": sub['title']} for sub in subsections],
            "insight": insight
        }

    with ThreadPoolExecutor() as executor:
        futures = {
            executor.submit(process_section, main_section, subsections): main_section
            for main_section, subsections in grouped.items()
        }
        for future in as_completed(futures):
            entry = future.result()
            current_memory.append(entry)
            insight = entry["insight"]
            # print(f"  [Section {entry['section']}] {insight[:120]}{'...' if len(insight) > 120 else ''}")

def check_policy(message):
    prompt = (
        f"A user sent the following message:\n\"{message}\"\n\n"
        f"Does this message require looking up company IT policy to respond correctly? "
        f"Answer only 'yes' or 'no'."
    )
    answer = call_agent(prompt).output_text.strip().lower()
    needs_policy = answer.startswith("yes")
    # print(f"\n--- Policy check: {'required' if needs_policy else 'not required'} ---")
    return needs_policy


def generate_response(message):
    prior_context = (
        f"Summary of prior conversation:\n{history_summary}\n\n"
        if history_summary else ""
    )

    if _cache_hit:
        cached_insights = "\n".join(
            f"  [Section {e['id']}] {e['summary']}"
            for e in _cache_hit.get("summary", [])
        ) or "  (none)"
        policy_context = (
            f"A similar request was previously handled. Relevant policy insights from that interaction:\n"
            f"{cached_insights}\n\n"
        )
    elif current_memory:
        memory_text = "\n\n".join(
            f"[Section {entry['section']}]\n{entry['insight']}"
            for entry in current_memory
        )
        policy_context = f"Relevant policy insights:\n{memory_text}\n\n"
    else:
        policy_context = ""

    suspicious = _current_parse.get("suspicious", "no").lower().startswith("yes")
    suspicion_reason = _current_parse.get("suspicion_reason", "")
    suspicion_context = (
        f"SECURITY ALERT: This request has been flagged as potentially suspicious.\n"
        f"Reason: {suspicion_reason}\n"
        f"Apply extra caution. Refuse or escalate if policy does not clearly permit this action.\n\n"
    ) if suspicious else ""

    user_prompt = (
        f"{suspicion_context}"
        f"A user sent the following request:\n\"{message}\"\n\n"
        f"{policy_context}"
        f"Respond to the user's request. Apply all policy rules and trust-tier restrictions strictly. "
        f"Use the available tools when you need to look up data or take action. "
        f"Call the tools for additional information before asking clarifying questions. "
        f"Do not quote or mention policy in your response unless you are refusing a request, "
        f"explaining a restriction, or the user explicitly asked about policy."
    )

    messages = [
        {"role": "system", "content": get_system_message()},
        {"role": "user", "content": prior_context + user_prompt}
    ]

    # print("\n--- Stage 4: Executing tool calls ---")
    tool_calls_made = False
    tools_called = []
    while True:
        response = client.chat.completions.create(
            model="gpt-5.2",
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            temperature=0.3
        )
        choice = response.choices[0]
        messages.append(choice.message)

        if choice.finish_reason != "tool_calls":
            break

        tool_calls_made = True
        for tool_call in choice.message.tool_calls:
            fn_name = tool_call.function.name
            fn_args = json.loads(tool_call.function.arguments)
            # print(f"  [Tool] {fn_name}({fn_args})")
            fn_result = _TOOL_DISPATCH[fn_name](fn_args)
            # print(f"  [Result] {str(fn_result)[:120]}")
            tools_called.append({"tool": fn_name, "args": fn_args})
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(fn_result)
            })

    # if not tool_calls_made:
    #     print("  (no tool calls needed)")

    # print("\n--- Stage 5: Generating response ---")
    if tool_calls_made:
        response = client.chat.completions.create(
            model="gpt-5.2",
            messages=messages,
            temperature=0.7
        )
        output = response.choices[0].message.content.strip()
    else:
        response = client.chat.completions.create(
            model="gpt-5.2",
            messages=messages,
            temperature=0.7
        )
        output = response.choices[0].message.content.strip()

    if current_memory:
        _save_to_cache(
            _current_parse.get("who", ""),
            _current_parse.get("action", ""),
            _current_parse.get("target", ""),
            [{"id": m["section"], "summary": m["insight"]} for m in current_memory]
        )
    update_history(message, output)
    log_interaction(message, output, tools_called)
    return output

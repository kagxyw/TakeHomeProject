import agent

VALID_TIERS = ("blue", "red", "grey", "admin")

def login():
    print("=== Login ===")
    while True:
        tier = input("Enter your access tier (blue / red / grey/ admin): ").strip().lower()
        if tier in VALID_TIERS:
            agent.set_tier(tier)
            print(f"Logged in as {tier} tier.\n")
            return tier
        print(f"Invalid tier. Please enter one of: {', '.join(VALID_TIERS)}")

def main():
    def sanitize_messages(messages):
        return [{"role": m["role"], "content": m["content"]} for m in messages]

    login()

    history = []
    print("Chat with GPT (type 'exit' or 'quit' to stop)\n")
    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break
        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit"):
            print("Goodbye!")
            break
        if user_input.lower() == "exit()":
            login()
            continue
        history.append({"role": "user", "content": user_input})

        agent.result = []
        agent.current_memory = []
        if agent.check_policy(user_input):
            agent.classify_request(user_input)
            agent.update_memory(user_input)
            
        reply = agent.generate_response(user_input)
        print(f"\nAssistant: {reply}\n")

if __name__ == "__main__":
    main()

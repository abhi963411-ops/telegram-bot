MAX_TELEGRAM_LENGTH = 3900


def split_message(text: str) -> list[str]:
    if len(text) <= MAX_TELEGRAM_LENGTH:
        return [text]
    chunks: list[str] = []
    while text:
        if len(text) <= MAX_TELEGRAM_LENGTH:
            chunks.append(text)
            break
        cut = text.rfind("\n", 0, MAX_TELEGRAM_LENGTH)
        if cut < 200:
            cut = text.rfind(" ", 0, MAX_TELEGRAM_LENGTH)
        if cut < 200:
            cut = MAX_TELEGRAM_LENGTH
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return chunks


def format_response(original: str, understanding: str, solution: str,
                    explanation: str, final_answer: str, verification: str,
                    missing: list[str]) -> str:
    if missing:
        missing_text = "\n".join(f"- {item}" for item in missing)
        return (
            "🧠 NEW QUESTION ANALYZED\n\n"
            f"Question:\n{original[:3000]}\n\n"
            "Understanding: More information is required.\n\n"
            f"Missing information:\n{missing_text}\n\n"
            "Please reply with the missing details."
        )
    return (
        "🧠 NEW QUESTION ANALYZED\n\n"
        f"Question:\n{original[:3000]}\n\n"
        f"Understanding:\n{understanding[:3000]}\n\n"
        f"Solution:\n{solution[:6000]}\n\n"
        f"Explanation:\n{explanation[:4000]}\n\n"
        f"Final Answer:\n{final_answer[:3000]}\n\n"
        f"Verification:\n{verification[:3000]}"
    )

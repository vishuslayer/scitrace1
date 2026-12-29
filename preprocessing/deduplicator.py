def remove_duplicate_lines(text: str) -> str:
    """
    Remove duplicate lines from dataset.
    """
    lines = text.splitlines()
    unique_lines = list(dict.fromkeys(lines))
    return "\n".join(unique_lines)

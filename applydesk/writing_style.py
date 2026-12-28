"""The user's own writing guide, which the agent follows when it writes answers and cover letters for them."""

from .agent_contract import object_fields

MAX_LENGTH = 40000
USE = ("Follow this guide's advice on voice, structure and prose in answers and cover letters. It never overrides ApplyDesk's "
       "rules: facts come only from the profile, resume and listing, and you do not search other apps or files for writing "
       "samples, interview the user or save drafts. A cover letter is saved only with write_cover_letter.")


def read_style(workspace):
    """The saved guide, or blank when the user has not added one."""
    return workspace.store.get("writing_style", "main", {"text": ""})["text"]


def save_style(workspace, data):
    """Save the guide apart from the profile, so editing it never unconfirms facts."""
    object_fields(data, ["text"])
    if not isinstance(data["text"], str) or len(data["text"]) > MAX_LENGTH:
        raise ValueError(f"Enter your writing style as text of at most {MAX_LENGTH:,} characters.")
    workspace.store.put("writing_style", "main", {"text": data["text"].strip()})
    return {"saved": True}


def style_for_agent(workspace):
    """The guide with how it applies to application answers and cover letters."""
    text = read_style(workspace)
    return {"style": text, "use": USE if text else "No writing style is saved. Write plainly, specifically and in the first person."}

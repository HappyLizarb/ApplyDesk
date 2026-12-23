"""The user's saved search defaults and standing application answers."""

from .profile import role_preferences


def expected_base_salary(minimum):
    """How to answer expected pay: the posted top amount, else the minimum the user saved in Profile."""
    if minimum:
        yearly = int(minimum)
        unlisted = (f"use the user's minimum desired salary, {yearly:,} US dollars annually "
                    f"({yearly / 12:,.2f} monthly or {yearly / 2080:,.2f} hourly at 2,080 hours/year); "
                    "if the form uses another currency, ask the user")
    else:
        unlisted = "ask the user, because no minimum desired salary is saved in Profile"
    return ("For expected base pay, request the highest posted base amount applicable to this role and location. "
            "Exclude bonuses, equity, allowances and total compensation. Use the amount and currency from the posting "
            f"and express it in the form's pay period. If base pay is unlisted, {unlisted}. For a dropdown choose the range "
            "containing the target. This preference applies only to expected pay, never current or previous pay.")


def search_scope(profile, locations):
    """Home address and work authorization never silently become search preferences."""
    industries = [row["name"] for row in profile["industries"] if row.get("name")]
    levels = profile["preferences"]["levels"]
    if not profile["confirmed"]:
        raise ValueError("Confirm your profile before unattended applications.")
    return {"industries": industries, "levels": levels, "locations": locations, "role_preferences": role_preferences(profile)}

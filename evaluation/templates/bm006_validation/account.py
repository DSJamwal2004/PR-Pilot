"""User account registration validation module."""


def validate_registration(username: str, email: str, age: int) -> bool:
    """Validate user registration inputs.

    Requirements:
    - username: alphanumeric, between 3 and 20 characters inclusive.
    - email: must contain '@' and '.'
    - age: must be between 13 and 120 inclusive.

    Raises:
        ValueError: If any input fails validation criteria.
    """
    # Flawed implementation: only checks email, ignores username format and age bounds
    if "@" not in email or "." not in email:
        raise ValueError("Invalid email format")

    return True

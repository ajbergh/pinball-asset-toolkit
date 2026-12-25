"""Machine identity validation independent of discovery providers."""

def validate_machine(machine: dict) -> None:
    for key in ("id", "name", "manufacturer"):
        if not isinstance(machine.get(key), str) or not machine[key].strip():
            raise ValueError(f"machine.{key} must be a nonempty string")
    year = machine.get("year")
    if type(year) is not int or not 1900 <= year <= 2100:
        raise ValueError("machine.year must be an integer between 1900 and 2100")
    for key in ("editions", "aliases"):
        values = machine.get(key, [])
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() for v in values
        ):
            raise ValueError(f"machine.{key} must be a list of nonempty strings")
        if len({v.casefold() for v in values}) != len(values):
            raise ValueError(f"machine.{key} contains duplicates")

"""Bigger worlds: actors generated from a list of countries and roles."""
from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml

SMALL = "small"
FICTION = ("This is a fictional sandbox. Country names only stand for the size of an economy.")
FICTION_PROMPT = FICTION + " Do not name or imitate real people."


@lru_cache(maxsize=1)
def load_countries() -> dict:
    return yaml.safe_load(resources.files("sgisim.data").joinpath("countries.yaml").read_text(encoding="utf-8"))


def sizes() -> list[str]:
    return [SMALL, *load_countries()["sizes"]]


def describe_world(world: dict) -> dict:
    """{size} or {countries: number | [ids], roles} -> {size, countries: [ids], roles: [names]}, strongest country first."""
    data = load_countries()
    unknown = set(world) - {"size", "countries", "roles"}
    if unknown:
        raise ValueError(f"world: unknown setting(s) {', '.join(sorted(unknown))}")
    ids = [c["id"] for c in data["countries"]]
    size, wanted = world.get("size"), world.get("countries")
    if wanted is None:
        if size not in data["sizes"]:
            raise ValueError(f"unknown world size '{size}' (use one of: {', '.join(sizes())})")
        wanted = data["sizes"][size]
    if isinstance(wanted, int) and not isinstance(wanted, bool):
        if not 1 <= wanted <= len(ids):
            raise ValueError(f"countries must be from 1 to {len(ids)}")
        wanted = ids[:wanted]
    if not isinstance(wanted, list) or not wanted or set(map(str, wanted)) - set(ids):
        raise ValueError(f"countries must be a number or a list of: {', '.join(ids)}")
    roles = world.get("roles") or list(data["roles"])
    if not isinstance(roles, list) or set(map(str, roles)) - set(data["roles"]):
        raise ValueError(f"roles must be a list of: {', '.join(data['roles'])}")
    return {"size": size or "custom", "countries": [i for i in ids if i in wanted], "roles": [r for r in data["roles"] if r in roles]}


def generate_actors(world: dict, own_actors: list[dict]) -> list[dict]:
    """The scenario's own actors with the shutdown power stay; the others give their weight to the countries."""
    data = load_countries()
    kept = [a for a in own_actors if "shutdown" in (a.get("powers") or [])]
    total_weight = max(1, len(own_actors) - len(kept))
    chosen = [c for c in data["countries"] if c["id"] in world["countries"]]
    gdp = sum(c["gdp"] for c in chosen)
    shares = {r: data["roles"][r]["share"] for r in world["roles"]}
    out = list(kept)
    first_two = [c["id"] for c in chosen[:2]]
    for c in chosen:
        for role in world["roles"]:
            r = data["roles"][role]
            rival = next((o for o in first_two if o != c["id"]), None) if role == "government" and c["id"] in first_two else None
            out.append({"id": f"{c['id']}_{role}", "name": f"{c['name']}, {role}", "role": f"{role} of {c['name']}",
                        "country": c["id"], "group": role, "interests": r["interests"], "powers": r.get("powers", []),
                        "controller": r["controller"], "allowed": r.get("allowed", []),
                        "rival_of": f"{rival}_government" if rival else None,
                        "resources": round(data["resources_per_sqrt_gdp"] * c["gdp"] ** 0.5, 1),
                        "weight": total_weight * c["gdp"] / gdp * shares[role] / sum(shares.values())})
    return out

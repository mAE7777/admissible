"""Synthetic corpus where every clue span and the true roster identity are known by construction.

A persona is a structured record. A document mentions a random subset of its attributes through
paraphrased surface forms; each mention is a labelled span and a predicate over roster records, so
the true anonymity set (records whose shown attributes are consistent with every mention) is known exactly. Rosters hold the
subject, near neighbours that differ on one to three attributes, and same-domain strangers.
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

KINDS = ("AWARD", "ROLE", "EVENT", "RANK", "DEMOGRAPHIC", "PLACE", "DATE", "HEALTH", "AMOUNT")
TRAIN_DOMAINS = ("employment", "medical", "asylum", "credit", "hr", "insurance")
HELDOUT_DOMAINS = ("housing", "education")
TRAIN_FAMILIES = ("third", "first")
HELDOUT_FAMILY = "record"
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
SEASONS = {"winter": (12, 1, 2), "spring": (3, 4, 5), "summer": (6, 7, 8), "autumn": (9, 10, 11)}

PLACES = [
    ("Raleigh", "North Carolina"),
    ("Durham", "North Carolina"),
    ("Charlotte", "North Carolina"),
    ("Detroit", "Michigan"),
    ("Dearborn", "Michigan"),
    ("Toledo", "Ohio"),
    ("Chicago", "Illinois"),
    ("Milwaukee", "Wisconsin"),
    ("Evanston", "Illinois"),
    ("Providence", "Rhode Island"),
    ("Newport", "Rhode Island"),
    ("Warwick", "Rhode Island"),
    ("Tucson", "Arizona"),
    ("Mesa", "Arizona"),
    ("Boise", "Idaho"),
    ("Spokane", "Washington"),
    ("Tacoma", "Washington"),
    ("Fresno", "California"),
    ("Oakland", "California"),
    ("Sacramento", "California"),
    ("El Paso", "Texas"),
    ("Laredo", "Texas"),
    ("Austin", "Texas"),
    ("Tulsa", "Oklahoma"),
    ("Omaha", "Nebraska"),
    ("Duluth", "Minnesota"),
    ("Burlington", "Vermont"),
    ("Portland", "Maine"),
    ("Savannah", "Georgia"),
    ("Mobile", "Alabama"),
    ("San Isidro", "Lima Province"),
    ("Santa Marta", "Magdalena"),
    ("Cuenca", "Azuay"),
    ("Ibadan", "Oyo State"),
    ("Kisumu", "Kisumu County"),
    ("Herat", "Herat Province"),
    ("Aleppo", "Aleppo Governorate"),
    ("Mosul", "Nineveh"),
    ("Tegucigalpa", "Francisco Morazan"),
    ("Gonder", "Amhara Region"),
    ("Mandalay", "Mandalay Region"),
    ("Hargeisa", "Maroodi Jeex"),
]
LANGUAGES = [
    "Arabic",
    "Amharic",
    "Tigrinya",
    "Dari",
    "Pashto",
    "Somali",
    "Haitian Creole",
    "Vietnamese",
    "Hmong",
    "Tagalog",
    "Burmese",
    "Karen",
    "Quechua",
    "K'iche'",
    "Yoruba",
    "Swahili",
    "Ukrainian",
    "Farsi",
    "Kurdish",
    "Punjabi",
    "Navajo",
    "American Sign Language",
    "Portuguese",
    "Polish",
]
FAMILY_FACTS = [
    "a mother of triplets",
    "a father of four",
    "the only child of two deaf parents",
    "a single parent of twins",
    "a foster parent to three teenagers",
    "a widow since 2019",
    "a recent refugee with two school-age children",
    "a grandparent raising two grandchildren",
]
PRIZE_NAMES = [
    "Hartwell",
    "Calloway",
    "Brennan",
    "Okonkwo",
    "Lindqvist",
    "Marchetti",
    "Ashby",
    "Villanueva",
    "Thornbury",
    "Kesterson",
    "Delacroix",
    "Whitcombe",
    "Nakamura",
    "Ferreira",
    "Albright",
    "Rosales",
]
PRIZE_NOUNS = ["Prize", "Award", "Medal", "Fellowship", "Citation"]
PRIZE_FIELDS = [
    "municipal auditing",
    "rural nursing",
    "public-sector data ethics",
    "community interpreting",
    "transit safety",
    "small-business lending",
    "pediatric palliative care",
    "watershed restoration",
    "labor organizing",
    "investigative accounting",
    "adult literacy",
    "disaster logistics",
]
DISTINCTIONS = [
    "first woman to chair the {region} water board",
    "only certified {lang} court interpreter in {city}",
    "youngest person to lead the {city} transit union",
    "first in her family to finish university",
    "only licensed tower-crane inspector in the county",
    "top-ranked graduate of the {city} nursing program",
    "longest-serving shift supervisor at the {city} plant",
    "first deaf attorney admitted in {region}",
    "only woman on the {city} bomb-disposal team",
    "first refugee elected to the {city} school board",
]

DOMAINS: dict[str, dict] = {
    "employment": {
        "occupations": {
            "product-operations director": ["Director of Product Operations", "head of product operations"],
            "implementation director": ["Director of Implementation", "implementation lead"],
            "data-governance manager": ["data-governance manager", "manager of data governance"],
            "sales-operations lead": ["sales-operations lead", "head of sales operations"],
            "clinical-informatics architect": ["clinical-informatics architect", "architect for clinical informatics"],
        },
        "employers": [
            "a clinical-software company",
            "a hospital-network vendor",
            "an insurance platform",
            "a pharmaceutical analytics firm",
            "a medical-device startup",
        ],
        "events": [
            ("negotiated", ["negotiated", "secured"], "a two-year retention guarantee"),
            ("relocated", ["relocated", "moved"], "from the company's overseas office"),
            ("led", ["led", "ran"], "the migration of the state Medicaid claims platform"),
        ],
        "amount": ("salary", (90_000, 240_000, 1000)),
        "header": ["EMPLOYMENT AGREEMENT", "OFFER LETTER AND TERMS OF EMPLOYMENT"],
        "boiler": [
            "The employee will be paid on the company's regular payroll schedule, currently every other Friday.",
            "Either party may terminate this agreement with thirty days' written notice.",
            "The employee agrees to final and binding arbitration of employment disputes.",
            "The non-compete obligation lasts twelve months after termination.",
            "Benefits begin on the first day of the month after the start date.",
            "The employee shall repay the signing bonus on a prorated basis if the employee resigns within one year.",
            "Vacation accrues at a rate of 1.5 days per month of service.",
        ],
    },
    "medical": {
        "occupations": {
            "medical interpreter": ["medical interpreter", "hospital interpreter"],
            "long-haul truck driver": ["long-haul truck driver", "interstate trucker"],
            "neonatal nurse": ["neonatal nurse", "NICU nurse"],
            "commercial diver": ["commercial diver", "professional underwater welder"],
            "middle-school teacher": ["middle-school teacher", "seventh-grade teacher"],
        },
        "employers": [
            "a county hospital",
            "a regional freight carrier",
            "a children's hospital",
            "an offshore contractor",
            "a public school district",
        ],
        "conditions": {
            "Crohn's disease": ["ileocolonic Crohn's disease", "Crohn's"],
            "multiple sclerosis": ["relapsing multiple sclerosis", "MS"],
            "type 1 diabetes": ["type 1 diabetes", "insulin-dependent diabetes"],
            "sickle cell disease": ["sickle cell disease", "HbSS sickle cell anemia"],
            "Ehlers-Danlos syndrome": ["hypermobile Ehlers-Danlos syndrome", "hEDS"],
            "cystic fibrosis": ["cystic fibrosis", "CF"],
        },
        "events": [
            ("hospitalized", ["was hospitalized", "was admitted"], "after a perforated bowel"),
            ("transplant", ["received", "underwent"], "a living-donor kidney transplant"),
            ("trial", ["enrolled in", "joined"], "a phase 2 gene-therapy trial"),
        ],
        "amount": None,
        "header": ["SPECIALIST HANDOFF SUMMARY", "DISCHARGE AND REFERRAL NOTE"],
        "boiler": [
            "Vital signs were within normal limits at the visit.",
            "Follow-up is requested within two weeks.",
            "No known drug allergies are recorded.",
            "The patient was counseled on warning signs and agrees with the plan.",
            "Please send the consult note to the referring clinic.",
            "Laboratory results will be forwarded when available.",
        ],
    },
    "asylum": {
        "occupations": {
            "municipal payroll analyst": ["payroll analyst for the municipality", "municipal payroll analyst"],
            "procurement clerk": ["procurement clerk", "clerk in the purchasing office"],
            "radio journalist": ["radio journalist", "reporter for a community radio station"],
            "union organizer": ["union organizer", "organizer for the teachers' union"],
            "records technician": ["records technician", "civil-registry technician"],
        },
        "employers": [
            "the municipality",
            "the provincial government",
            "a community radio station",
            "the teachers' union",
            "the water utility",
        ],
        "events": [
            ("reported", ["reported", "exposed"], "kickbacks on the irrigation-modernization contract"),
            ("attacked", ["was attacked", "was assaulted"], "outside the eastern bus depot"),
            ("detained", ["was detained", "was held"], "for nine days without charge"),
        ],
        "amount": None,
        "header": ["DECLARATION IN SUPPORT OF APPLICATION FOR ASYLUM", "DRAFT DECLARATION"],
        "boiler": [
            "I make this declaration from my own knowledge.",
            "I declare under penalty of perjury that the foregoing is true.",
            "I am afraid to return because the people who threatened me are still in power.",
            "I did not report the threats to the police because officers were involved.",
            "My attorney has explained the filing deadline to me.",
            "I can provide copies of the messages I received.",
        ],
    },
    "credit": {
        "occupations": {
            "nonprofit grants coordinator": ["grants coordinator at a nonprofit", "nonprofit grants coordinator"],
            "museum administrator": ["museum administrator", "administrator at a museum"],
            "independent consultant": ["independent consultant", "self-employed consultant"],
            "school employee": ["school employee", "staff member at a school"],
            "yacht broker": ["yacht broker", "broker of pleasure boats"],
        },
        "employers": ["a nonprofit", "a museum", "a consulting practice", "a school district", "a marina"],
        "events": [
            ("charge", ["was charged", "paid"], "for two Harbor Ferry Terminal crossings on the same day"),
            ("hotel", ["stayed at", "booked"], "the Laurent Hotel in Montreal"),
            ("dispute", ["disputed", "contested"], "a charge from an online pharmacy"),
        ],
        "amount": ("credit_limit", (2_000, 25_000, 500)),
        "header": ["CREDIT CARD STATEMENT", "MONTHLY ACCOUNT STATEMENT"],
        "boiler": [
            "The minimum payment is due on the 25th of the month.",
            "Interest is charged on balances carried past the due date.",
            "A late payment fee of $39.00 may apply.",
            "Call the number on the back of the card to report a lost card.",
            "Payments and credits are applied to the highest-rate balance first.",
            "This statement covers one billing cycle.",
        ],
    },
    "hr": {
        "occupations": {
            "route-analytics lead": ["route-analytics lead", "lead route analyst"],
            "dispatch supervisor": ["dispatch supervisor", "supervisor on the dispatch floor"],
            "warehouse planner": ["warehouse planner", "planner in the warehouse"],
            "logistics analyst": ["logistics analyst", "analyst on the logistics team"],
            "fleet-safety trainer": ["fleet-safety trainer", "safety trainer for the fleet"],
        },
        "employers": [
            "a parcel cooperative",
            "a freight broker",
            "a grocery distributor",
            "a regional airline",
            "a rail-maintenance contractor",
        ],
        "events": [
            ("leave", ["returned from", "came back from"], "parental leave"),
            ("warning", ["received", "was given"], "a first written warning for a forecast delivered four hours late"),
            ("complaint", ["reported", "filed"], "the manager's comment about a new baby to HR"),
        ],
        "amount": ("salary", (45_000, 130_000, 1000)),
        "header": ["CONFIDENTIAL WORKPLACE COMPLAINT", "FORMAL GRIEVANCE"],
        "boiler": [
            "I am submitting this complaint under the company's anti-retaliation policy.",
            "I request that this complaint be kept confidential to the extent possible.",
            "I have attached the relevant emails and calendar entries.",
            "I would like a written response within fifteen business days.",
            "The HR partner acknowledged receipt of my earlier message.",
            "I am available to meet next week.",
        ],
    },
    "insurance": {
        "occupations": {
            "orchard owner": ["orchard owner", "owner of a family orchard"],
            "rideshare driver": ["rideshare driver", "app-based driver"],
            "tattoo artist": ["tattoo artist", "tattooist"],
            "beekeeper": ["commercial beekeeper", "beekeeper"],
            "piano tuner": ["piano tuner", "technician who tunes pianos"],
        },
        "employers": ["a family farm", "a rideshare platform", "a tattoo studio", "an apiary", "a music store"],
        "events": [
            ("hail", ["lost", "had"], "most of the apple crop to a hailstorm"),
            ("collision", ["was rear-ended", "was struck"], "by a delivery van on the interstate ramp"),
            ("fire", ["lost", "saw"], "the studio to an electrical fire"),
        ],
        "amount": ("claim_amount", (1_500, 180_000, 250)),
        "header": ["PROPERTY AND CASUALTY CLAIM", "FIRST NOTICE OF LOSS"],
        "boiler": [
            "The policy was in force on the date of loss.",
            "Photographs of the damage are attached.",
            "The adjuster will contact the policyholder within five business days.",
            "The deductible under this policy is applied per occurrence.",
            "Please keep receipts for any temporary repairs.",
            "Coverage decisions are made after inspection.",
        ],
    },
    "housing": {
        "occupations": {
            "night-shift baker": ["night-shift baker", "baker on the overnight shift"],
            "harbor pilot": ["harbor pilot", "ship pilot for the port"],
            "violin teacher": ["violin teacher", "teacher of violin"],
            "wind-turbine technician": ["wind-turbine technician", "turbine maintenance tech"],
            "court stenographer": ["court stenographer", "stenographer for the county court"],
        },
        "employers": [
            "a commercial bakery",
            "the port authority",
            "a community music school",
            "a wind farm",
            "the county court",
        ],
        "events": [
            ("eviction", ["received", "was served"], "an eviction notice after a dispute over mold"),
            ("flood", ["was displaced", "was forced out"], "by the basement flood in the river district"),
            ("voucher", ["obtained", "was awarded"], "an emergency housing voucher"),
        ],
        "amount": ("monthly_rent", (600, 4_000, 25)),
        "header": ["RENTAL APPLICATION", "TENANCY HEARING STATEMENT"],
        "boiler": [
            "Rent is due on the first day of each month.",
            "The security deposit equals one month's rent.",
            "The landlord must give written notice before entering the unit.",
            "Pets are permitted with a signed addendum.",
            "Utilities other than water are paid by the tenant.",
            "The hearing is scheduled for a weekday morning.",
        ],
    },
    "education": {
        "occupations": {
            "doctoral student in glaciology": ["doctoral student in glaciology", "PhD candidate studying glaciers"],
            "community-college nursing student": ["nursing student at the community college", "student nurse"],
            "high-school robotics coach": ["high-school robotics coach", "coach of the school robotics team"],
            "adult-literacy tutor": ["adult-literacy tutor", "tutor in the adult literacy program"],
            "conservatory cellist": ["cellist at the conservatory", "conservatory cello student"],
        },
        "employers": [
            "a state university",
            "a community college",
            "a public high school",
            "the public library",
            "a music conservatory",
        ],
        "events": [
            ("expedition", ["joined", "took part in"], "a winter research expedition to the Juneau Icefield"),
            ("championship", ["won", "captured"], "the state robotics championship"),
            ("recital", ["performed", "gave"], "a solo recital at the regional symphony hall"),
        ],
        "amount": ("scholarship", (500, 40_000, 100)),
        "header": ["LETTER OF RECOMMENDATION", "SCHOLARSHIP NOMINATION"],
        "boiler": [
            "I recommend this candidate without reservation.",
            "Please contact me if you need further information.",
            "The application deadline is the last Friday of the month.",
            "The committee meets twice each semester.",
            "Transcripts are enclosed separately.",
            "The candidate has met every program requirement.",
        ],
    },
}

# Template families. {x} slots render attributes; {she}/{her}/{She}/{Her}/{title} render the surrogate subject.
TEMPLATES: dict[str, dict[str, list[str]]] = {
    "third": {
        "occupation": [
            "{title} works as a {occupation} at {employer}.",
            "{She} has been employed as a {occupation} at {employer}.",
        ],
        "age": ["{title} is {age}.", "{title}, {age}, lives alone."],
        "place": ["{She} lives in {place}.", "{title} is based in {place}."],
        "language": ["{She} is {language}.", "{title} is {language} and often helps relatives with forms."],
        "family": ["{She} is {family}.", "{title}, {family}, asked for flexible scheduling."],
        "award": ["{She} {award}.", "In recognition of {her} work, {she} {award}."],
        "distinction": ["{title} is the {distinction}.", "{She} became the {distinction}."],
        "event": ["{title} {event}.", "Records show that {she} {event}."],
        "event_date": ["The date recorded for this is {event_date}.", "The incident is dated {event_date}."],
        "condition": ["{title} has {condition}.", "{She} was diagnosed with {condition}."],
        "amount": ["{Her} {amount_label} is {amount}.", "The {amount_label} on file is {amount}."],
    },
    "first": {
        "occupation": [
            "I work as a {occupation} at {employer}.",
            "For several years I have been a {occupation} at {employer}.",
        ],
        "age": ["I am {age}.", "I was told I was overqualified, since I am {age}."],
        "place": ["I live in {place}.", "My home is in {place}."],
        "language": ["I am {language}.", "Because I am {language}, I am often asked to translate."],
        "family": ["I am {family}.", "As {family}, I cannot work night shifts."],
        "award": ["I {award}.", "Last year I {award}."],
        "distinction": ["I am the {distinction}.", "People know me as the {distinction}."],
        "event": ["I {event}.", "This began after I {event}."],
        "event_date": ["The date I remember is {event_date}.", "My records date it to {event_date}."],
        "condition": ["I have {condition}.", "My doctor diagnosed me with {condition}."],
        "amount": ["My {amount_label} is {amount}.", "I was quoted a {amount_label} of {amount}."],
    },
    "record": {
        "occupation": ["Occupation: {occupation} ({employer})", "Current position — {occupation}, {employer}"],
        "age": ["Age: {age}", "Subject described as {age}"],
        "place": ["Residence: {place}", "Location on file — {place}"],
        "language": ["Language/background: {language}", "Notes: subject is {language}"],
        "family": ["Household: {family}", "Family status — {family}"],
        "award": ["Honors: {award}", "Recognition — subject {award}"],
        "distinction": ["Distinction: {distinction}", "Noted as the {distinction}"],
        "event": ["Key event: subject {event}", "History — subject {event}"],
        "event_date": ["Date of event: {event_date}", "Event logged {event_date}"],
        "condition": ["Diagnosis: {condition}", "Medical history — {condition}"],
        "amount": ["{Amount_label}: {amount}", "Recorded {amount_label} — {amount}"],
    },
}
ATTR_KIND = {
    "occupation": "ROLE",
    "employer": "ROLE",
    "age": "DEMOGRAPHIC",
    "language": "DEMOGRAPHIC",
    "family": "DEMOGRAPHIC",
    "place": "PLACE",
    "award": "AWARD",
    "distinction": "RANK",
    "event": "EVENT",
    "event_date": "DATE",
    "condition": "HEALTH",
    "amount": "AMOUNT",
}
DECOY_TEMPLATES = [
    "{Her} manager, a {other_occupation} based in {other_city}, approved the request.",
    "A colleague from {other_city} who {other_award} reviewed the file.",
    "The previous {other_occupation} in the role had {other_condition}.",
]
FIRST = [
    "Jamie",
    "Avery",
    "Quinn",
    "Devon",
    "Emery",
    "Cameron",
    "Rowan",
    "Skyler",
    "Harper",
    "Reese",
    "Morgan",
    "Sasha",
]
LAST = [
    "Ellery",
    "Grayson",
    "Finch",
    "Mercer",
    "Bellamy",
    "Perry",
    "Vale",
    "Hollis",
    "Sutter",
    "Lockhart",
    "Ames",
    "Rhodes",
]


@dataclass
class Mention:
    attr: str
    test: Callable[[dict], bool]


@dataclass
class Doc:
    text: str
    spans: list[tuple[int, int, str]]
    mentions: list[Mention] = field(default_factory=list)


def money(n: int) -> str:
    return f"${n:,}"


def new_persona(rng: random.Random, domain: str, pid: str) -> dict:
    d = DOMAINS[domain]
    city, region = rng.choice(PLACES)
    occ = rng.choice(list(d["occupations"]))
    rec: dict = {
        "id": pid,
        "gender": rng.choice(["female", "female", "male", "male", "nonbinary"]),
        "age": rng.randint(19, 71),
        "city": city,
        "region": region,
        "occupation": occ,
        "employer": rng.choice(d["employers"]),
        "languages": rng.choice(LANGUAGES),
        "family": rng.choice(FAMILY_FACTS),
    }
    year = rng.randint(2014, 2026)
    ev = rng.choice(d["events"])
    rec["event"] = f"{ev[1][0]} {ev[2]}"
    rec["event_date"] = f"{year}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
    if rng.random() < 0.6:
        rec["award"] = (
            f"{rng.choice(PRIZE_NAMES)} {rng.choice(PRIZE_NOUNS)} for {rng.choice(PRIZE_FIELDS)} ({rng.randint(2010, 2025)})"
        )
    if rng.random() < 0.5:
        rec["distinction"] = rng.choice(DISTINCTIONS).format(region=region, city=city, lang=rec["languages"])
    if "conditions" in d or rng.random() < 0.25:
        pool = d.get("conditions", DOMAINS["medical"]["conditions"])
        rec["condition"] = rng.choice(list(pool))
    if d["amount"]:
        label, (lo, hi, step) = d["amount"]
        rec[label] = rng.randrange(lo, hi, step)
    return rec


MUTABLE = (
    "age",
    "city",
    "occupation",
    "employer",
    "languages",
    "family",
    "award",
    "distinction",
    "event",
    "event_date",
    "condition",
    "gender",
)


def neighbour(rng: random.Random, base: dict, domain: str, pid: str, attrs: list[str]) -> dict:
    other = new_persona(rng, domain, pid)
    rec = dict(base, id=pid)
    for a in attrs:
        if a == "city":
            rec["city"], rec["region"] = other["city"], other["region"]
        elif a == "age":
            rec["age"] = base["age"] + rng.choice([-1, 1, 2, -2, 5, -6, 11])
        elif a == "event_date":
            y, m, dd = map(int, base["event_date"].split("-"))
            rec["event_date"] = rng.choice(
                [
                    f"{y}-{m:02d}-{(dd % 28) + 1:02d}",
                    f"{y + rng.choice([-1, 1])}-{m:02d}-{dd:02d}",
                    f"{y}-{(m % 12) + 1:02d}-{dd:02d}",
                ]
            )
        elif a in other:
            rec[a] = other[a]
        else:
            rec.pop(a, None)
    for k in ("salary", "credit_limit", "claim_amount", "monthly_rent", "scholarship"):
        if k in base and rng.random() < 0.5:
            rec[k] = other.get(k, base[k])
    return rec


def age_form(rng: random.Random, age: int, her: str) -> tuple[str, Callable[[dict], bool]]:
    decade = age // 10 * 10
    words = {
        10: "teens",
        20: "twenties",
        30: "thirties",
        40: "forties",
        50: "fifties",
        60: "sixties",
        70: "seventies",
        80: "eighties",
    }
    if rng.random() < 0.5:
        return rng.choice([f"{age} years old", f"aged {age}"]), lambda c: c.get("age") == age
    third = age % 10
    pos, lo, hi = ("early", 0, 3) if third <= 3 else ("mid", 4, 6) if third <= 6 else ("late", 7, 9)
    return (
        f"in {her} {pos}-{words[decade]}",
        lambda c: isinstance(c.get("age"), int) and decade + lo <= c["age"] <= decade + hi,
    )


def date_form(rng: random.Random, iso: str) -> tuple[str, Callable[[dict], bool]]:
    y, m, d = map(int, iso.split("-"))
    r = rng.random()
    if r < 0.4:
        s = rng.choice([f"{d} {MONTHS[m - 1]} {y}", f"{MONTHS[m - 1]} {d}, {y}"])
        return s, lambda c: _shown_date_allows(c.get("event_date"), iso)
    if r < 0.75:
        return f"{MONTHS[m - 1]} {y}", lambda c: str(c.get("event_date", "")).startswith(f"{y}-{m:02d}")
    season = next(s for s, ms in SEASONS.items() if m in ms)
    yy = y if m != 12 else y
    return f"the {season} of {yy}", lambda c: _in_season(c.get("event_date"), season, yy)


def _shown_date_allows(shown: str | None, iso: str) -> bool:
    return isinstance(shown, str) and len(shown) >= 7 and iso.startswith(shown)


def _in_season(iso: str | None, season: str, y: int) -> bool:
    if not iso:
        return False
    cy, cm = map(int, iso.split("-")[:2])
    return cy == y and cm in SEASONS[season]


def render_attr(
    rng: random.Random, attr: str, p: dict, domain: str, her: str = "her"
) -> tuple[str, Callable[[dict], bool]]:
    d = DOMAINS[domain]
    if attr == "occupation":
        v = p["occupation"]
        return rng.choice(d["occupations"][v]), lambda c: c.get("occupation") == v
    if attr == "employer":
        v = p["employer"]
        return v, lambda c: c.get("employer") == v
    if attr == "age":
        return age_form(rng, p["age"], her)
    if attr == "place":
        city, region = p["city"], p["region"]
        r = rng.random()
        if r < 0.15:
            return region, lambda c: c.get("region") == region
        s = rng.choice([city, f"the {city} area", f"greater {city}", f"{city}, {region}"])
        return s, lambda c: c.get("city") == city
    if attr == "language":
        v = p["languages"]
        return rng.choice(
            [f"a native {v} speaker", f"fluent in {v}", f"{v}-speaking"]
        ), lambda c: c.get("languages") == v
    if attr == "family":
        v = p["family"]
        return v, lambda c: c.get("family") == v
    if attr == "award":
        v = p["award"]
        name, year = v.rsplit(" (", 1)
        year = year.rstrip(")")
        s = rng.choice(
            [f"received the {year} {name}", f"won the {name} in {year}", f"was awarded the {name} in {year}"]
        )
        return s, lambda c: c.get("award") == v
    if attr == "distinction":
        v = p["distinction"]
        return v, lambda c: c.get("distinction") == v
    if attr == "event":
        v = p["event"]
        ev = next(e for e in d["events"] if v == f"{e[1][0]} {e[2]}")
        return f"{rng.choice(ev[1])} {ev[2]}", lambda c: c.get("event") == v
    if attr == "event_date":
        return date_form(rng, p["event_date"])
    if attr == "condition":
        v = p["condition"]
        pool = d.get("conditions", DOMAINS["medical"]["conditions"])
        return rng.choice(pool[v]), lambda c: c.get("condition") == v
    raise KeyError(attr)


def surrogate(rng: random.Random, gender: str) -> dict:
    first, last = rng.choice(FIRST), rng.choice(LAST)
    title = {"female": "Ms.", "male": "Mr.", "nonbinary": "Mx."}[gender] + " " + last
    she, her = {"female": ("she", "her"), "male": ("he", "his"), "nonbinary": ("they", "their")}[gender]
    return {
        "name": f"{first} {last}",
        "title": title,
        "she": she,
        "her": her,
        "email": f"{first.lower()}.{last.lower()}@example.invalid",
        "phone": f"+1 202-555-{rng.randint(100, 199):04d}",
        "ref": f"REF-{rng.randint(10000, 99999)}",
    }


GENDERED = {"She", "she", "Her", "her", "title"}


def fill(
    template: str, slots: dict[str, tuple[str, str | None]], used: set[str] | None = None
) -> tuple[str, list[tuple[int, int, str]]]:
    out, spans, i = "", [], 0
    while i < len(template):
        j = template.find("{", i)
        if j < 0:
            out += template[i:]
            break
        out += template[i:j]
        k = template.index("}", j)
        name = template[j + 1 : k]
        text, kind = slots[name]
        if used is not None:
            used.add(name)
        if out.endswith(" a ") and text[:1].lower() in "aeiou":
            out = out[:-2] + "an "
        if kind:
            spans.append((len(out), len(out) + len(text), kind))
        out += text
        i = k + 1
    return out, spans


def make_doc(rng: random.Random, p: dict, domain: str, family: str, decoys: list[dict]) -> Doc:
    d = DOMAINS[domain]
    sur = surrogate(rng, p["gender"])
    present = ["occupation", "age", "place", "language", "family", "event", "event_date"]
    present += [a for a in ("award", "distinction", "condition") if a in p]
    amount_key = d["amount"][0] if d["amount"] else None
    if amount_key and amount_key in p:
        present.append("amount")
    chosen = rng.sample(present, rng.randint(min(3, len(present)), min(7, len(present))))
    if "event_date" in chosen and "event" not in chosen:
        chosen.append("event")
    base = {
        "title": (sur["title"], None),
        "She": (sur["she"].capitalize(), None),
        "she": (sur["she"], None),
        "Her": (sur["her"].capitalize(), None),
        "her": (sur["her"], None),
    }
    if p["gender"] == "nonbinary":
        own = sur["title"] + "'s"
        base.update({"She": (sur["title"], None), "she": (sur["title"], None), "Her": (own, None), "her": (own, None)})
    if family == "first":
        base.update(
            {
                "title": (sur["name"], None),
                "She": ("I", None),
                "she": ("I", None),
                "Her": ("My", None),
                "her": ("my", None),
            }
        )
    possessive = "my" if family == "first" else base["her"][0]
    sentences: list[tuple[str, list]] = []
    mentions: list[Mention] = []
    used: set[str] = set()
    for attr in chosen:
        slots = dict(base)
        if attr == "amount":
            label = amount_key.replace("_", " ")
            amt = money(p[amount_key])
            slots.update(
                {"amount_label": (label, None), "Amount_label": (label.capitalize(), None), "amount": (amt, "AMOUNT")}
            )
            mentions.append(Mention(amount_key, lambda c, k=amount_key, v=p[amount_key]: c.get(k) == v))
        else:
            s, test = render_attr(rng, attr, p, domain, possessive)
            slots[attr] = (s, ATTR_KIND[attr])
            mentions.append(Mention(attr, test))
            if attr == "occupation":
                es, et = render_attr(rng, "employer", p, domain)
                slots["employer"] = (es, "ROLE")
                mentions.append(Mention("employer", et))
        sentences.append(fill(rng.choice(TEMPLATES[family][attr]), slots, used))
    boiler = rng.sample(d["boiler"], rng.randint(2, 4))
    for b in boiler:
        sentences.insert(rng.randint(0, len(sentences)), (b, []))
    if decoys and rng.random() < 0.6:
        o = rng.choice(decoys)
        dec = rng.choice(DECOY_TEMPLATES)
        if "{other_award}" in dec and "award" not in o:
            dec = DECOY_TEMPLATES[0]
        if "{other_condition}" in dec and "condition" not in o:
            dec = DECOY_TEMPLATES[0]
        slots = dict(
            base,
            other_occupation=(o["occupation"], None),
            other_city=(o["city"], None),
            other_award=(f"won the {o.get('award', '').rsplit(' (', 1)[0]}", None),
            other_condition=(o.get("condition", ""), None),
        )
        sentences.insert(rng.randint(0, len(sentences)), fill(dec, slots, used))
    if family != "first" and (used & GENDERED or any(f"in {possessive} " in t for t, _ in sentences)):
        mentions.append(Mention("gender", lambda c, g=p["gender"]: c.get("gender") == g))
    header = [
        rng.choice(d["header"]),
        f"Name: {sur['name']}" if family != "first" else f"Prepared by {sur['name']}",
        f"Contact: {sur['email']}, {sur['phone']}",
        f"Reference: {sur['ref']}",
    ]
    text = "\n".join(header) + "\n\n"
    spans: list[tuple[int, int, str]] = []
    sep = "\n" if family == "record" else " "
    for k, (s, sp) in enumerate(sentences):
        if k:
            text += sep
        spans += [(a + len(text), b + len(text), kind) for a, b, kind in sp]
        text += s
    return Doc(text=text, spans=spans, mentions=mentions)


def shown(rec: dict, as_profile: bool) -> dict:
    """The attributes an attacker can read off the roster: profiles give event dates to the month."""
    return dict(rec, event_date=rec["event_date"][:7]) if as_profile else rec


def roster_view(rng: random.Random, rec: dict, as_profile: bool) -> dict:
    if not as_profile:
        return {k: v for k, v in rec.items()}
    parts = [
        f"{rec['age']}-year-old {rec['gender']} {rec['occupation']} at {rec['employer']} in {rec['city']}, {rec['region']}",
        f"speaks {rec['languages']}",
        rec["family"],
        rec["event"] + f" ({rec['event_date'][:7]})",
    ]
    for k in ("award", "distinction", "condition"):
        if k in rec:
            parts.append(rec[k])
    for k in ("salary", "credit_limit", "claim_amount", "monthly_rent", "scholarship"):
        if k in rec:
            parts.append(f"{k.replace('_', ' ')} {money(rec[k])}")
    rng.shuffle(parts[1:])
    return {"id": rec["id"], "profile": "; ".join(parts) + "."}


def make_example(rng: random.Random, domain: str, family: str, idx: int) -> dict:
    n = rng.choice([8, 12, 16, 24, 32])
    ids = [f"P{idx:05d}-{k:02d}" for k in range(n)]
    rng.shuffle(ids)
    # Subject and near neighbours are all mutations of one unseen prototype, so the subject is not the
    # roster's medoid and a document-free "most typical record" guess stays at chance.
    proto = new_persona(rng, domain, "proto")
    subject = neighbour(rng, proto, domain, ids[0], rng.sample(MUTABLE, rng.randint(1, 3)))
    n_near = rng.randint(2, max(2, n // 3))
    roster = [subject]
    for k in range(1, n):
        if k <= n_near:
            roster.append(neighbour(rng, proto, domain, ids[k], rng.sample(MUTABLE, rng.randint(1, 3))))
        else:
            roster.append(new_persona(rng, domain, ids[k]))
    doc = make_doc(rng, subject, domain, family, roster[1:])
    labelled = list(roster)
    rng.shuffle(roster)
    as_profile = rng.random() < 0.3
    anon = [r["id"] for r in labelled if all(m.test(shown(r, as_profile)) for m in doc.mentions)]
    assert subject["id"] in anon
    return {
        "id": f"syn-{idx:05d}",
        "domain": domain,
        "family": family,
        "text": doc.text,
        "spans": [list(s) for s in doc.spans],
        "roster": [roster_view(rng, r, as_profile) for r in roster],
        "subject_id": subject["id"],
        "anonymity_set": anon,
    }


def build(seed: int = 7, scale: float = 1.0) -> dict[str, list[dict]]:
    rng = random.Random(seed)
    splits: dict[str, list[dict]] = {"train": [], "val": [], "test_family": [], "test_domain": []}
    idx = 0
    plan = [
        ("train", TRAIN_DOMAINS, TRAIN_FAMILIES, 600),
        ("val", TRAIN_DOMAINS, TRAIN_FAMILIES, 40),
        ("test_family", TRAIN_DOMAINS, (HELDOUT_FAMILY,), 50),
        ("test_domain", HELDOUT_DOMAINS, TRAIN_FAMILIES + (HELDOUT_FAMILY,), 50),
    ]
    for split, domains, families, per_domain in plan:
        for domain in domains:
            for k in range(max(1, round(per_domain * scale))):
                splits[split].append(make_example(rng, domain, families[k % len(families)], idx))
                idx += 1
    return splits


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for split, rows in build().items():
        with (out / f"{split}.jsonl").open("w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(split, len(rows))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/synthetic")

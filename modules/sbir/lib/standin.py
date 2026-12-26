"""A stand-in for SBIR.gov, for a demo and the tests: invented solicitations and topics in the API's own shapes, made with no
network and no key. Nothing here is a real solicitation: every number starts with DEMO, and every topic is plausible but made up,
so a demo never shows a number someone could look up and find is not theirs."""

from datetime import date, timedelta


FIRST_MONTH = (2026, 12)   # the month whose numbers are the bare ones (DEMO-C01-01): the docs, the demo and the tests name them


def month_tag(today: date) -> str:
    """What a month adds to the numbers of its solicitations and topics, so each month's feed holds topics no earlier batch holds
    (a batch never reviews a topic twice, by its solicitation's number and its own): nothing for the first month, ``-2701`` for
    January 2027."""
    return "" if (today.year, today.month) == FIRST_MONTH else f"-{today:%y%m}"


def solicitations(today: date) -> list[dict]:
    """The stand-in's open solicitations, closing from six to ten weeks after ``today``: this month's three, each numbered for
    the month (:func:`month_tag`), then the one of the month before (``earlier``), whose two topics the feed still offers, with
    the same numbers every month, as a real feed does: a month whose earlier batch held them leaves them out."""
    def closes(days):
        return (today + timedelta(days=days)).isoformat()
    opened = (today - timedelta(days=10)).isoformat()
    return [*_numbered(_this_month(today, closes, opened), month_tag(today)), *earlier(today)]


def _numbered(sols: list[dict], tag: str) -> list[dict]:
    """The solicitations with ``tag`` after each number (a solicitation's, a topic's, a subtopic's) and in the address that
    names it."""
    if not tag:
        return sols
    out = []
    for sol in sols:
        sol = {**sol, "solicitation_number": sol["solicitation_number"] + tag, "solicitation_agency_url": sol["solicitation_agency_url"] + tag.lower()}
        sol["solicitation_topics"] = [
            {**t, "topic_number": t["topic_number"] + tag, "sbir_topic_link": t["sbir_topic_link"] + tag.lower(),
             "subtopics": [{**x, "subtopic_number": x["subtopic_number"] + tag} for x in t["subtopics"]]}
            for t in sol["solicitation_topics"]]
        out.append(sol)
    return out


def earlier(today: date) -> list[dict]:
    """The solicitation of the month before: its two topics are still open, so the feed offers them again (a month whose
    earlier batch held them leaves them out)."""
    return [{"solicitation_title": "Demo scientific data release 0", "solicitation_number": "DEMO-DOE-2026-00", "program": "SBIR",
             "phase": "Phase I", "agency": "Department of Energy", "branch": "Northfield Research (invented)", "solicitation_year": today.year + 1,
             "release_date": (today - timedelta(days=40)).isoformat(), "open_date": (today - timedelta(days=40)).isoformat(),
             "close_date": (today + timedelta(days=24)).isoformat(), "application_due_date": (today + timedelta(days=24)).isoformat(),
             "occurrence_number": "0", "solicitation_agency_url": "https://topics.example/demo/doe-2026-00", "current_status": "open",
             "solicitation_topics": [
                 {"topic_title": "Open-source tools to record where scientific data came from", "branch": "Data Systems (invented)",
                  "topic_number": "DEMO-C00-01", "sbir_topic_link": "https://topics.example/demo/doe-2026-00/c00-01",
                  "topic_description": "Laboratories cannot say which instrument, settings and cleaning steps produced a dataset. This topic "
                                       "asks for open-source software that records the origin of scientific data as it is made and "
                                       "answers where a number came from. Phase I shows it on one laboratory's instruments.",
                  "subtopics": []},
                 {"topic_title": "Python software for calibrating networks of field sensors", "branch": "Grid Research (invented)",
                  "topic_number": "DEMO-C00-02", "sbir_topic_link": "https://topics.example/demo/doe-2026-00/c00-02",
                  "topic_description": "Field sensors drift and disagree. Proposals should deliver software in Python that calibrates a "
                                       "network of sensors against each other and reports which ones to service, tested on public data.",
                  "subtopics": []},
             ]}]


def _this_month(today: date, closes, opened) -> list[dict]:
    return [
        {"solicitation_title": "Demo scientific software release 1", "solicitation_number": "DEMO-DOE-2027-01", "program": "SBIR",
         "phase": "Phase I", "agency": "Department of Energy", "branch": "Northfield Research (invented)", "solicitation_year": today.year + 1,
         "release_date": opened, "open_date": opened, "close_date": closes(52), "application_due_date": closes(52), "occurrence_number": "1",
         "solicitation_agency_url": "https://topics.example/demo/doe-2027-01", "current_status": "open",
         "solicitation_topics": [
             {"topic_title": "Open-source workflow tools for reproducible scientific computing", "branch": "Workflow Software (invented)",
              "topic_number": "DEMO-C01-01", "sbir_topic_link": "https://topics.example/demo/doe-2027-01/c01-01",
              "topic_description": "Researchers run long chains of analysis steps by hand and cannot rerun them a year later. This topic "
                                   "asks for open-source software, written in Python, that records each step of a scientific workflow, "
                                   "its inputs and the versions of the tools used, and reruns it on a laptop or a cluster. Phase I shows "
                                   "the recording and a rerun of one real analysis; the result must be released under an open licence.",
              "subtopics": []},
             {"topic_title": "Machine learning for noisy sensor data in energy systems", "branch": "Grid Research (invented)",
              "topic_number": "DEMO-C01-02", "sbir_topic_link": "https://topics.example/demo/doe-2027-01/c01-02",
              "topic_description": "Sensors on an aging power network report noisy and missing readings. Proposals should apply machine "
                                   "learning in Python to clean the readings and flag faults early, tested on public data, with the "
                                   "code and the trained models released for others to check.",
              "subtopics": []},
             {"topic_title": "Hypersonic thermal coatings for test articles", "branch": "Heat Testing (invented)",
              "topic_number": "DEMO-C01-03", "sbir_topic_link": "https://topics.example/demo/doe-2027-01/c01-03",
              "topic_description": "Coatings for test articles that must survive extreme heating. Proposals must show laboratory "
                                   "manufacture of coating samples and thermal chamber testing, with a small software tool that logs the "
                                   "chamber's sensor readings.",
              "subtopics": []},
         ]},
        {"solicitation_title": "Demo cyberinfrastructure release 2", "solicitation_number": "DEMO-NSF-2027-02", "program": "SBIR",
         "phase": "Phase I", "agency": "National Science Foundation", "branch": "Applied Ventures (invented)", "solicitation_year": today.year + 1,
         "release_date": opened, "open_date": opened, "close_date": closes(66), "application_due_date": closes(66), "occurrence_number": "2",
         "solicitation_agency_url": "https://topics.example/demo/nsf-2027-02", "current_status": "open",
         "solicitation_topics": [
             {"topic_title": "Research data pipelines on shared cloud infrastructure", "branch": "Shared Platforms (invented)",
              "topic_number": "DEMO-N02-01", "sbir_topic_link": "https://topics.example/demo/nsf-2027-02/n02-01",
              "topic_description": "Small labs move data between instruments, storage and analysis by hand. This topic seeks cloud "
                                   "infrastructure software, usable with open-source tools, that moves, checks and catalogues research "
                                   "data automatically, with an audit trail of who changed what. Phase I builds the pipeline for one "
                                   "partner lab.",
              "subtopics": [{"subtopic_number": "DEMO-N02-01a", "subtopic_title": "Cataloguing", "subtopic_description": "Searchable records of every dataset."},
                            {"subtopic_number": "DEMO-N02-01b", "subtopic_title": "Audit trail", "subtopic_description": "A record of each change."}]},
             {"topic_title": "Open-source libraries for numerical simulation on GPUs", "branch": "Workflow Software (invented)",
              "topic_number": "DEMO-N02-02", "sbir_topic_link": "https://topics.example/demo/nsf-2027-02/n02-02",
              "topic_description": "Simulation codes written for one kind of processor are hard to move. Proposals should deliver an "
                                   "open-source Python library that runs numerical simulations on graphics processors and on ordinary "
                                   "ones from the same code, with benchmarks against a published case.",
              "subtopics": []},
             {"topic_title": "Wearable biosensors for field medicine", "branch": "Field Sensing (invented)",
              "topic_number": "DEMO-N02-03", "sbir_topic_link": "https://topics.example/demo/nsf-2027-02/n02-03",
              "topic_description": "A wearable sensor patch that reads body chemistry for medics working far from a hospital. "
                                   "Phase I builds and tests prototype patches, with software that shows the sensor readings.",
              "subtopics": []},
         ]},
        {"solicitation_title": "Demo data and software release 3", "solicitation_number": "DEMO-NASA-2027-03", "program": "STTR",
         "phase": "Phase I", "agency": "National Aeronautics and Space Administration", "branch": "Orbital Programs (invented)",
         "solicitation_year": today.year + 1, "release_date": opened, "open_date": opened, "close_date": closes(44), "application_due_date": closes(44),
         "occurrence_number": "3", "solicitation_agency_url": "https://topics.example/demo/nasa-2027-03", "current_status": "open",
         "solicitation_topics": [
             {"topic_title": "Machine learning to find faint signals in satellite image archives", "branch": "Image Archives (invented)",
              "topic_number": "DEMO-S03-01", "sbir_topic_link": "https://topics.example/demo/nasa-2027-03/s03-01",
              "topic_description": "Decades of satellite images sit in archives that nobody can search by what is in them. This topic "
                                   "asks for machine learning software, in Python and open source, that finds faint changes in the "
                                   "images and explains each one, built with a university partner (STTR). Phase I works on one archive.",
              "subtopics": []},
             {"topic_title": "Cryogenic valve seals for lunar landers", "branch": "Cold Hardware (invented)",
              "topic_number": "DEMO-S03-02", "sbir_topic_link": "https://topics.example/demo/nasa-2027-03/s03-02",
              "topic_description": "Seals that stay tight in extreme cold. Proposals must test seal samples in a cold chamber and record the sensor readings.",
              "subtopics": []},
         ]},
    ]

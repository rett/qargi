"""A small command description for the site generator's golden build (the keys the generator reads from lib/commands.py)."""
TAGLINE = "Keep small things in order."
INTRO = "qargi keeps small things in order: a few commands, each with a verb or two. Inside a project's folder the project name can be left out."


def opt(flag, help, arg=None, type="none"):
    return {"flag": flag, "arg": arg, "help": help, "type": type}


def verb(summary, args=(), opts=(), desc="", examples=()):
    return {"summary": summary, "args": [list(a) + [False] if len(a) == 2 else list(a) for a in args],
            "opts": list(opts), "desc": desc, "examples": list(examples)}


COMMANDS = {
    "thing": {
        "summary": "Work with things",
        "desc": "A thing is one small item you keep.",
        "verbs": {
            "add": verb("Add a thing", [("NAME", "none"), ("PROJECT", "project")], [opt("--note", "a note kept with it", "TEXT")], "Adds it.",
                        ["qargi thing add first --note hello"]),
            "list": verb("List the things", [("PROJECT", "project", True)], [opt("--json", "print JSON")], "", ["qargi thing list"]),
        },
    },
    "status": {
        "summary": "Show where things stand",
        "usage": [("NAME", "none", True)],
        "opts": [opt("--short", "one line")],
        "examples": ["qargi status --short"],
    },
    "help": {"summary": "Print help for a command or a topic", "usage": [("TOPIC", "none", True)], "opts": []},
}
GROUPS = [("Keep things", ["thing", "status"]), ("Get help", ["help"])]
TOPICS = {"files": ("Where things are", ["Things are kept in one folder.", "Nothing is stored in a repository."])}
ENVIRONMENT = [("QARGI_HOME", "the folder that holds the things"), ("QARGI_PROJECT", "the project name")]
FILES = [("~/.qargi/things.json", "the things you keep")]
WORKFLOW = [("Once per project", ["qargi thing add first", "qargi status"])]

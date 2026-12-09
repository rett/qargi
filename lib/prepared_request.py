#!/usr/bin/env python3
"""Command requests prepared by the lead; RUN files never select a request.

The profile resolver remains agent for. This module binds its answer to the
runtime, catalog and effective policy, and validates explicit run overrides.
These are requested controls, not observations of the runtime's identity.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import provider as P
from procenv import clean_path

HERE = os.path.dirname(os.path.abspath(__file__))
GUIDANCE = "; re-prepare with qargi local prepare before running"
BINDINGS = ("runtime", "catalog", "composition", "selection", "policy")


class Invalid(ValueError):
    """A malformed or stale prepared request."""


def need(ok, message):
    if not ok:
        raise Invalid(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def validate(request):
    """Strict bounded shape, shared with the private lifecycle record reader."""
    need(type(request) is dict and set(request) == set(
        "schema project runtime mode role class selector profile base model model_id effort binding".split()),
        "invalid prepared command request fields")
    need(type(request["schema"]) is int and request["schema"] == 1 and request["mode"] == "command",
         "invalid prepared command request schema/mode")
    for key in ("project", "runtime", "role", "profile"):
        need(isinstance(request[key], str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", request[key]),
             "invalid prepared command request " + key)
    need(request["selector"] is None or (isinstance(request["selector"], str)
         and re.fullmatch(r"[a-z][a-z0-9-]{0,30}", request["selector"])), "invalid prepared profile selector")
    need((request["base"], request["class"]) in (("worker", "write"), ("reviewer", "read-only")),
         "invalid prepared command request base/class")
    for key in ("model", "model_id"):
        value = request[key]
        try:
            valid = isinstance(value, str) and 1 <= len(value.encode("utf-8")) <= 1024
        except UnicodeError:
            valid = False
        need(valid and all(ord(c) >= 32 and ord(c) != 127 for c in value), "invalid prepared command request " + key)
    need(request["effort"] in P.EFFORTS, "invalid prepared command request effort")
    b = request["binding"]
    need(type(b) is dict and set(b) == set(BINDINGS), "invalid prepared command request binding")
    for value in b.values():
        need(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "invalid prepared command request hash")
    return request


class OptionClass(Invalid):
    """A run option that the class of the run may not have (runtime-option-class): raised by prepare, printed as a refusal by main."""

    def __init__(self, runtime, option):
        super().__init__("the option %s of the runtime %s is for write runs, and this run is read-only" % (option, runtime))
        self.runtime, self.option = runtime, option


def run_options(project, runtime, profile, cls, comp=None):
    """(selected, enabled, declared): the options a run of PROFILE on RUNTIME carries (profiles.PROFILE.options of the project's answers, in the order stored, each once),
    the options the project enabled for RUNTIME (models.run_options.local.RUNTIME) and what the definition declares (dispatch.run_config.options). A run carries an option
    only when the profile selects it, the project enabled it and the definition declares it, and only a run whose class the option's declaration names among its
    classes (OptionClass otherwise, whatever the profile says: a write run for an option that names write, which every option does, a read-only run only for one
    that also names read-only; an option the definition does not declare is held to write, as before); the other cases are Invalid. A project and a profile with
    no options give ([], enabled, declared) and nothing here changes a run."""
    answers = P.project_answers(project) or {}
    enabled = P.run_options_of(answers).get(runtime, [])
    selected = list(dict.fromkeys(P.profile_options_of(answers, profile)))
    declared = P.declared_options((comp or P.compose(runtime, "local", project))["definition"]) if selected or enabled else {}
    for name in selected:
        classes = declared[name].get("classes") if name in declared and isinstance(declared[name], dict) else ["write"]
        if not isinstance(classes, list) or cls not in classes:
            raise OptionClass(runtime, name)
        need(name in enabled, "the profile %s selects the option %s, which project %s has not enabled for the runtime %s (qargi provider enable %s --runtime %s --option %s)"
             % (profile, name, project, runtime, project, runtime, name))
        need(name in declared, "the definition of the runtime %s declares no option %s (dispatch.run_config.options)%s" % (runtime, name, GUIDANCE))
        why = P.option_binding_problem(answers, runtime, name, declared)
        need(why is None, "%s%s" % (why, GUIDANCE))
    return selected, enabled, declared


def options_text(declared, names):
    """The words of the RUN_OPTIONS= line: each option with what the definition says it is (outside the sandbox, may spend), one after the other."""
    out = []
    for n in names:
        words = P.option_words(declared.get(n) or {})
        out.append("%s (%s)" % (n, words) if words else n)
    return "; ".join(out)


def options_phrase(declared, names):
    """The words of the RUN_OPTIONS_PHRASE= line and of the task block: each option with the phrase its declaration names (what the owner's approval of it
    carries: what it opens), one after the other."""
    return "; ".join("%s: %s" % (n, (declared.get(n) or {}).get("phrase") or "no phrase") for n in names)


def outside_sandbox(declared, names):
    """The options among NAMES whose tool runs outside the runtime's sandbox (outside_sandbox of the declaration)."""
    return [n for n in names if (declared.get(n) or {}).get("outside_sandbox") is True]


def refusal_text(stderr):
    """The standard error of a refused verb without its contract line (the line a lead reads by machine, which says nothing here)."""
    return "\n".join(l for l in stderr.strip().splitlines() if not l.startswith("qargi-refusal/1 "))


def prepare(project, runtime, role, cls, selector=None):
    """The prepared request (see _prepare)."""
    return _prepare(project, runtime, role, cls, selector)[0]


def _prepare(project, runtime, role, cls, selector=None):
    """(request, chosen, declared, budget): resolve and bind before prepare creates RUN/TMP/clone artifacts; chosen and declared are the run options the digests of the
    request were made from (run_options), and budget the project's instruction-file budget for the runtime (models.instruction_budget.RUNTIME, None without
    one) its policy digest was made from, so whoever acts on them acts on what the request binds and not on a second read of the answers.

    The profile is resolved in RUNTIME, which agent for is told when the project has extra runtimes or RUNTIME is not its own: the option beats the
    runtime a profile names. The request of the project's own runtime is the one it was without extras: the answer of agent for is digested without
    its `runtime` key, and the enabling record of an extra runtime joins the policy only for an extra runtime."""
    comp = P.compose(runtime, "local", project)
    dispatch = comp["definition"].get("dispatch")
    need(isinstance(dispatch, dict) and dispatch.get("mode") == "command", "runtime dispatch mode changed" + GUIDANCE)
    primary, extra = P.local_runtimes_of(project)
    args = ["bash", HERE + "/agent.sh", "for", role, "--project", project, "--json"]
    if selector is not None:
        args += ["--profile", selector]
    if extra or runtime != primary:
        args += ["--runtime", runtime]
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            env=dict(os.environ, PATH=clean_path(), DA_NOSETUP="1"), close_fds=True, timeout=30)
    need(result.returncode == 0, refusal_text(result.stderr) or "command profile resolution failed")
    try:
        selection = json.loads(result.stdout)
        need(selection["mode"] == "command" and selection["class"] == cls, "command profile mode/class mismatch")
        model = selection["model"] or selection["model_id"]
        request = dict(schema=1, project=project, runtime=runtime, mode="command", role=role,
                       **{"class": cls}, selector=selector, profile=selection["profile"], base=selection["base"],
                       model=model, model_id=selection["model_id"], effort=selection["effort"])
    except (ValueError, KeyError, TypeError) as e:
        raise Invalid("malformed command profile resolution") from e
    models = P.models_of(runtime, "local", project=project)
    policy = {key: P.cap(runtime, "local", key, project=project) for key in (
        "per_dispatch_model_override", "per_dispatch_effort_override", "read_only_barrier")}
    policy["accept_no_barrier"] = P.accepted(project, "local")
    if runtime != primary:
        policy["enabled_extra"] = runtime
    # the run options bind only when there are some (the options the project enabled for the runtime and the ones the profile selects), so a project with none
    # keeps the request it always had and no run prepared before is stale
    chosen, enabled, declared = run_options(project, runtime, selection["profile"], cls, comp)
    if chosen or enabled:
        policy["run_options"] = {"enabled": enabled, "selected": chosen}
    budget = P.instruction_budget_of(P.project_answers(project) or {}).get(runtime)
    if budget is not None:                          # the project's instruction-file budget (models.instruction_budget.RUNTIME) binds only when set, as the options do
        policy["instruction_budget"] = budget
    profiles = (P.project_answers(project) or {}).get("profiles")
    selected_input = {"present": isinstance(profiles, dict) and selection["profile"] in profiles,
                      "value": profiles.get(selection["profile"]) if isinstance(profiles, dict) else None}
    with open(HERE + "/model-defaults.json", encoding="utf-8") as source:
        defaults = json.load(source)
    request["binding"] = dict(runtime=P.definition_hash(runtime), catalog=digest(models),
                              composition=digest(comp), selection=digest([{k: v for k, v in selection.items() if k != "runtime"}, selected_input, defaults]),
                              policy=digest(policy))
    return validate(request), chosen, declared, budget


def current(request, project, runtime, cls):
    """Fail closed on drift; never bless changed inputs or update private state. Returns (chosen, declared, budget): the run options the fresh prepare computed
    and the request was held equal to (run_options), and the instruction-file budget its policy digest was held equal with (None without one): the run's
    configuration file is planned from these and from no second read of the answers."""
    validate(request)
    need((project, runtime, cls) == (request["project"], request["runtime"], request["class"]),
         "prepared command request project/runtime/class drift" + GUIDANCE)
    try:
        fresh, chosen, declared, budget = _prepare(project, runtime, request["role"], cls, request["selector"])
    except (Invalid, P.ProviderError, subprocess.SubprocessError, OSError) as e:
        raise Invalid("prepared command request cannot be resolved: %s%s" % (e, GUIDANCE)) from e
    need(fresh == request, "prepared command request runtime/mode/catalog/profile/policy drift" + GUIDANCE)
    return chosen, declared, budget


def values(request, model, effort):
    """None means omitted; explicit empty values refuse. Do not mutate request."""
    runtime, project = request["runtime"], request["project"]
    ms = P.models_of(runtime, "local", project=project)
    name = request["model"]
    if model is not None:
        need(bool(model), "--model must not be empty")
        if model in P.TIERS:
            name = P.model_for(ms, model)
        else:
            row = next((r for r in ms["tiers"].values() if model in (r.get("model"), r.get("alias"))), None)
            need(row is not None or re.search(ms["pattern"] or r"^.+$", model),
                 "--model %s: neither a tier nor a model of the current catalog/pattern of %s" % (model, runtime))
            if row:
                name = (row.get("alias") if ms.get("use") == "alias" else None) or row["model"]
            else:
                name = model
        # Compare identities, so spelling a prepared id through its alias needs no override support.
        same = name == request["model"] or any(request["model_id"] == r.get("model") and name in (r.get("model"), r.get("alias"))
                                                for r in ms["tiers"].values())
        need(same or P.effective(runtime, "local", "per_dispatch_model_override", project=project) in ("yes", "partial"),
             "--model override is not supported by %s (per_dispatch_model_override); choose a profile and re-prepare" % runtime)
    level = request["effort"] if effort is None else effort
    need(level in ms["effort"], "--effort %s: one of %s" % (level, ", ".join(ms["effort"])))
    native = ms["effort"][level]
    need(effort is None or native is None or native == ms["effort"][request["effort"]]
         or P.effective(runtime, "local", "per_dispatch_effort_override", project=project) in ("yes", "partial"),
         "--effort override is not supported by %s (per_dispatch_effort_override); choose a profile and re-prepare" % runtime)
    notes = [] if native is not None else ["effort %s is dropped: %s has no control for it" % (level, runtime)]
    return name, native, notes, level


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == "mode":
            dispatch = P.definition(argv[1], "local").get("dispatch")
            need(dispatch is None or isinstance(dispatch, dict), "invalid runtime dispatch data")
            print((dispatch or {}).get("mode", ""))
            return 0
        if argv and argv[0] == "with-options":               # a project name has no hyphen, so no project is taken for this word
            # with-options PROJECT RUNTIME ROLE CLASS [PROFILE]: {"request": the request, "options": the words of the RUN_OPTIONS= line, "" when the run carries none,
            # "phrases": the words of the RUN_OPTIONS_PHRASE= line, "outside": the options whose tool runs outside the sandbox}, all from the one prepare, so the
            # lines say what the request binds
            need(len(argv) in (5, 6), "prepared request requires with-options PROJECT RUNTIME ROLE CLASS [PROFILE]")
            request, chosen, declared, _ = _prepare(*argv[1:5], selector=argv[5] if len(argv) == 6 else None)
            print(json.dumps({"request": request, "options": options_text(declared, chosen) if chosen else "",
                              "phrases": options_phrase(declared, chosen) if chosen else "", "outside": outside_sandbox(declared, chosen)}, sort_keys=True))
            return 0
        need(len(argv) in (4, 5), "prepared request requires PROJECT RUNTIME ROLE CLASS [PROFILE]")
        print(json.dumps(prepare(*argv[:4], selector=argv[4] if len(argv) == 5 else None), sort_keys=True))
        return 0
    except OptionClass as e:
        import refusal
        return refusal.refuse("runtime-option-class", [("name", e.runtime), ("option", e.option)], verb="local prepare", project=argv[1] if argv[0] == "with-options" else argv[0])
    except (Invalid, P.ProviderError, subprocess.SubprocessError, OSError) as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

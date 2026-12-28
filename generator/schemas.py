"""The v1 wire schemas evolve independently of the source catalogue."""
from pathlib import Path
from jsonschema import Draft202012Validator as Validator, FormatChecker
from referencing import Registry, Resource

from .common import decode

VERSION = "1.0.0"
BASE = "https://api.opentanuki.com/v1/schemas/"
S = {"type": "string", "minLength": 1}
N = {"type": "integer", "minimum": 1}
D = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
O = {"type": "object"}
NULLABLE = {"type": ["string", "null"]}


def obj(**fields):
    return {"type": "object", "required": list(fields), "properties": fields}


def array(item):
    return {"type": "array", "items": item}


def ref(name):
    return {"$ref": name + ".schema.json"}


def values(item):
    return {"type": "object", "additionalProperties": item}


def generate():
    schemas = {p.name.split(".")[0]: decode(p.read_bytes())
               for p in (Path(__file__).resolve().parents[1] / "schemas").glob("*.schema.json")}
    schemas["verification"]["properties"]["targets"]["minItems"] = 1
    fields = {
        "map": dict(arity=N, objects=array(S), results=array(ref("summary")), problems=values(ref("problem")),
                    algorithms=array(S), circuits=array(S), implementations=array(S), kernels=array(S),
                    software=array(S), benchmarks=array(S)),
        "object": dict(maps=array(S), operations=values(array(S)), incoming=array(O)),
        "family": dict(families=array(S), objects=array(S)),
        "domain": dict(facts=array(S), belongs_to=array(S)),
        "algorithm": dict(circuits=array(S), implementations=array(S)),
        "circuit": dict(program=O, implementations=array(S)),
        "implementation": dict(kernels=array(S), benchmarks=array(S)),
        "kernel": dict(artifacts=array(D)), "question": dict(theorems=array(S)),
    }
    for name, schema in schemas.items():
        if name not in ("common", "straight-line-program"):
            schema["properties"]["_meta"] = obj(revision=N, changed=S, **fields.get(name, {}))
            schema["required"].append("_meta")
            if name == "map":
                schema["properties"]["_meta"]["properties"]["program"] = ref("straight-line-program")
    update = dict(update=S, previous_update=NULLABLE, generated_at={"type": "string", "format": "date-time"})
    pair = dict(map=S, revision=N, selection_id=D)
    variant = obj(id=S, backend=S, architecture=S, requires=array(S), fused_multiply_add={"type": "boolean"},
                  artifacts=array(obj(sha256=D, os=S, architecture=S, abi_version=N,
                                      data_types=array(S), layouts=array(S))))
    impl = obj(id=S, slug=S, algorithm=S, circuit=S, circuit_revision=N, instance=S,
               parameters=O, domain=NULLABLE, basis={}, input_dimensions=array(N), output_dimension=N,
               layouts=array(S), data_types=array(S), batched={"type": "boolean"},
               conditions=O, default={"type": "boolean"}, kernels=array(variant))
    winner = dict(kernel=S, implementation=S, circuit=S, algorithm=S, backend=S,
                  score={"type": "number", "minimum": 0})
    native = obj(**winner, artifact=D, benchmark=S)
    reference = obj(**winner, kernels_revision=S, timing_digest=D, stability_digest=D, fingerprint=D)
    scores = {"type": "object", "minProperties": 1, "properties": {
        "fastest": native, "most_accurate": values(values(native))}}
    profile = obj(instance=S, platform=O, protocol=S, workload={}, dtype=S, layout=S, batch_size=N,
                  domain=NULLABLE, basis={}, input_dimensions=array(N), output_dimension=N, conditions=O)
    schemas.update(
        leaders=obj(**pair, profiles=values(obj(profile=profile, leaders=scores)),
                    reference={"anyOf": [{"type": "null"}, obj(profile=O, leaders=values(reference))]}),
        summary=obj(id=S, revision=N, instance=S, measure=O, model=O, relation=S),
        retired=obj(id=S, name=S, _meta=obj(revision=N, changed=S, retired=obj(status=S, reason=S))),
        manifest=obj(**update, api_version={"const": VERSION}, database_revision=S,
                     api_revision=S, proof_graphs_revision=S, kernels_revision=NULLABLE,
                     native_index=NULLABLE, publication_policy={"const": "lean-verified"},
                     statistics=O, snapshot=obj(url=S, size_bytes=N, sha256=D),
                     revocations=obj(keys=array(S), artifacts=array(D)), signing_keys=array(S),
                     trust_revision=D, attestations_revision=D),
        index=obj(collection=S, ids=values(obj(collection=S, name=S)), slugs=values(S), aliases=values(array(S))),
        directory=obj(collections=values(S)), changes=obj(update=S, updates=array(S)),
        change=obj(**update, added=array(S), changed=array(S), retired=array(S),
                   refresh=array(S), remove=array(S)),
        snapshot=obj(update=S, files=values(O)),
        domains=values({"anyOf": [ref("domain"), ref("retired")]}),
        measures=values(values({"anyOf": [ref("measure"), ref("retired")]})),
        models=values(values({"anyOf": [ref("model"), ref("retired")]})),
        vocabulary=obj(implies=values(array(S)), predicates=array(S),
                       predicate_semantics=values(obj(subject=S, operation=S, operands=array(S)))),
        bounds=obj(map=S, revision=N, instances=values(O), results=array(ref("summary")),
                   intervals=array(obj(instance=S, domain=S, parameters=O, measure=O, model=O,
                                       lower={}, upper={}, exact={}, lower_results=array(S),
                                       upper_results=array(S), conflict={"type": "boolean"}))),
        candidates=obj(**pair, implementations=array(impl)),
        performance=obj(**pair, measurements=array(obj(instance=S, kernel=S, artifact=D, dtype=S,
                                                        layout=S, benchmark=S, protocol=S, platform=O,
                                                        workload={}, batch_size=N))),
        envelope=obj(key_id=S, payload=S, signature=S),
        descriptor=obj(sha256=D, size_bytes=N, url=S, format={"enum": ["so", "dylib", "dll"]},
                       os=S, architecture=S, abi_version=N, source_revision=S,
                       exports=array(obj(map=S, algorithm=S, implementation=S, circuit=S,
                                         kernel=S, dtype=S, layout=S, requires=array(S), symbol=S))),
    )
    for name, schema in schemas.items():
        schema["$id"] = BASE + name + ".schema.json"
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        Validator.check_schema(schema)
    return schemas


class Contract:
    def __init__(self):
        self.schemas = generate()
        registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in self.schemas.values())
        self.validators = {k: Validator(s, registry=registry, format_checker=FormatChecker())
                           for k, s in self.schemas.items()}

    def check_metadata(self, name, row, prior):
        """The source fields were checked on publication. Validate the new navigation separately."""
        meta = dict(row["_meta"])
        old = prior["_meta"]
        if name == "map":
            # Both collections check each entry independently, with no size constraint.
            summaries = {v["id"]: v for v in old["results"]}
            meta["results"] = [v for v in meta["results"] if v != summaries.get(v["id"])]
            meta["problems"] = {k: v for k, v in meta["problems"].items() if v != old["problems"].get(k)}
            if meta.get("program") == old.get("program"):
                meta.pop("program", None)
        schema = self.schemas[name]["properties"]["_meta"]
        validator = self.validators[name].evolve(schema=schema)
        err = next(validator.iter_errors(meta), None)
        if err:
            raise ValueError(f"{name}._meta {err.json_path}: {err.message[:350]}")
        return row

    def check(self, name, data):
        err = next(self.validators[name].iter_errors(data), None)
        if err:
            raise ValueError(f"{name} {err.json_path}: {err.message[:350]}")
        return data

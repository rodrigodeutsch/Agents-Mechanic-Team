# Workflow: automotive requests

Single source of truth for paths, call counts and gates. Calls are a budget, not a target.

## 1. Pick the path

| Request | Calls |
|---|---|
| Add one of the owner's cars, or complete its technical sheet ("adicionar meu carro", "comprei um carro") | 2: `vehicle-registrar` (asks, saves, writes the sheet), then `fact-checker` on the sheet. Its `needs_input` questions go to the human as they are, and the answers go back to it in the next brief |
| Concept with nothing vehicle-specific ("what is a CVT?", "what does a lambda sensor do?") | 0: answer yourself, and say it is general |
| Price of a car ("is R$ 62k fair?", "what is my car worth?") | 2: `price-analyst`, `fact-checker` |
| Parts price or part number | 2: `price-analyst`, `fact-checker` |
| Symptom or fault code, diagnosis only | 1 to 2: `mechanic`; `fact-checker` if it names a cause as likely with medium or high confidence |
| "How do I fix/replace X myself" | 2: `mechanic` (guide with safety level), `fact-checker`. Red level: `mechanic` only, no steps |
| Repair cost ("how much will this cost?") | 3: `mechanic` (parts and labour list), `price-analyst`, `fact-checker` |
| Maintenance plan, fluids, "what is due at 60,000 km" | 2: `maintenance-planner`, `fact-checker` |
| Buying a used car | 3 to 4: `buying-inspector`, `price-analyst` if a price is given, `paperwork-advisor` if documents are in doubt, `fact-checker` |
| IPVA, licensing, transfer, fines, recalls | 2: `paperwork-advisor`, `fact-checker` |

## 2. Gates

- **INTAKE (every path except concepts and adding a car, which is the intake itself):** `garage/<car>/vehicle.md` must have make, model, model year, version, engine, fuel, transmission and mileage (and state for paperwork). A `Car:` line in the prompt names the human's own car: its file is generated from `config/garage.yaml`, so never edit it; ask the human to fill the missing fields there, or offer to complete them with `vehicle-registrar`. For any other car (one being bought, a friend's), write the file yourself from the request. If not, stop and ask the human for exactly the missing fields. A buying request may use the listing's data.
- **SAFETY:** a report with `safety.level` red means no steps go to the human: explain the risk and refer to a professional (dealer, specialised shop). Amber steps always go out with the report's hazards and the "stop and call a professional if" line. A symptom that could make the car unsafe opens the final answer with "do not drive".
- **VERIFY:** any report with claims of kind `spec`, `procedure`, `price` or `legal`, or with a `safety` level, goes to `fact-checker` before the final answer. Its brief carries the artifact paths and the claim ids, never the author's reasoning. `blocker` or `major` findings go back to the author once, verbatim in `findings`; after that, drop the claim or mark it "unverified" in the answer. A hook blocks the run from finishing until a fact-check report has come back.

## 3. Final answer

In the human's language, at most 15 lines:
1. The answer, with "do not drive" first when it applies.
2. Confidence in plain words, and why (which sources).
3. What is unknown or unverified, and who can confirm it (manual, dealer, mechanic, Senatran).
4. The files written, and the next step.

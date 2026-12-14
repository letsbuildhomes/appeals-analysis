"""The layers between the scan and the research row, as pure functions.

Each layer reads only the records above it and returns one plain record:

    ScanResult  {question id: {option: probability}}
    Plan        gate outcomes (with the numbers used), whether the docket proceeds,
                and the steps to run with their variants
    StepResult  per step: prompt, reply, parsed answer, quote checks
    Facts       {field id: {answer, quotes, source, probability, conflict}}
    Derived     {derive id: answer}
    Row         the flat research row

The executor (run.py) calls these in order and stores what they return.
"""
from datetime import date
import re

from appeals.graph import expr as E
from appeals.graph.nodes import SCOPE, ChoiceSet, YesNoSet
from appeals.graph.values import NONE_FOUND, NOT_STATED, OUT_OF_SCOPE, ListOf


# ---- scan -> base and step prompts -----------------------------------------------------------

def top(dist):
    return max(dist, key=dist.get) if dist else None


def confidence(pipeline, dist, best):
    """How sure the scan was of its answer, in words: its probability against the `sure` threshold."""
    return 'fairly confident' if dist.get(best, 0) >= pipeline.thresholds['sure'] else 'uncertain'


def _answered(pipeline, ask, dist):
    """A scan question and its answer, in words: the question, then what the scan answered and how sure it was."""
    best = top(dist)
    ask = ask if ask.rstrip().endswith(('.', '?')) else f'{ask.rstrip()}.'
    return f'{ask} The scan answered "{best}" and was {confidence(pipeline, dist, best)}.' if best else ask


def claims(pipeline, scan):
    """The scan's answers as a list, one question per line, for the Base."""
    return '\n'.join(f'- {_answered(pipeline, q.ask, scan[q.id])}' for q in pipeline.scan.flat() if scan.get(q.id))


def claim(pipeline, scan, ref):
    """One placeholder in a step prompt: the scan's question and its answer, in words (no question IDs)."""
    node = pipeline.nodes.get(ref)
    if isinstance(node, YesNoSet):
        flagged = [k for k in node.items if scan.get(f'{node.id}.{k}', {}).get('yes', 0) >= pipeline.thresholds['check']]
        return f'{node.ask} The scan flagged: {", ".join(flagged) or "none"}.'
    if isinstance(node, ChoiceSet):
        read = '; '.join(f'{k}: {top(scan.get(f"{node.id}.{k}", {}))}' for k in node.items)
        return f'The scan read: {read}.'
    dist = scan.get(ref, {})
    owner = pipeline.nodes.get(ref.split('.')[0])
    if isinstance(owner, ChoiceSet):            # the step asks the question itself: name the likeliest answer that applies
        best = top({k: v for k, v in dist.items() if k != owner.null})
        return best or 'no answer'
    question = next((q for q in pipeline.scan.flat() if q.id == ref), None)
    return _answered(pipeline, question.ask if question else ref, dist)


# ---- plan ----------------------------------------------------------------------------

def plan(pipeline, scan):
    """Evaluate every gate, decide whether the docket proceeds, and list the steps to run.

    A step's `only_if` is settled here when it reads only the scan; one that reads
    earlier steps' answers is marked `depends` and checked just before the step runs.
    """
    gates = {}
    for gate in pipeline.gates:
        trace = []
        ctx = E.Context(scan=scan, thresholds=pipeline.thresholds, gates=gates, trace=trace)
        gates[gate.id] = {'passed': bool(gate.when.evaluate(ctx)), 'condition': gate.when.text(), 'terms': trace}
    ctx = E.Context(scan=scan, thresholds=pipeline.thresholds, gates=gates, trace=[])
    proceeds = bool(pipeline.proceed.evaluate(ctx))
    step_ids = {s.id for s in pipeline.steps}
    steps = []
    for step in pipeline.steps:
        runs = proceeds and (step.when is None or gates[step.when.id]['passed'])
        reason = 'runs' if runs else 'docket does not proceed' if not proceeds else f'gate {step.when.id} did not pass'
        entry = {'step': step.id, 'runs': runs, 'variant': '', 'reason': reason}
        if runs and step.only_if is not None:
            if step.only_if.refs() & step_ids:
                entry['depends'] = step.only_if.text()
            else:
                trace = []
                ok = bool(step.only_if.evaluate(E.Context(scan=scan, thresholds=pipeline.thresholds, gates=gates,
                                                          trace=trace)))
                entry.update(runs=ok, terms=trace, reason='runs' if ok else f'condition not met: {step.only_if.text()}')
        if entry['runs'] and step.choose is not None:
            entry['variant'] = step.choose.evaluate(E.Context(scan=scan, thresholds=pipeline.thresholds, gates=gates))
        steps.append(entry)
    return {'gates': gates, 'proceeds': proceeds, 'proceed_condition': pipeline.proceed.text(),
            'proceed_terms': ctx.trace, 'steps': steps,
            'calls': sum(s['runs'] for s in steps)}


def condition_met(pipeline, step, scan, gates, answers):
    """Whether a step's `only_if` holds, given earlier steps' answers. Returns (met, trace)."""
    trace = []
    ctx = E.Context(scan=scan, thresholds=pipeline.thresholds, gates=gates, steps=answers, trace=trace)
    return bool(step.only_if.evaluate(ctx)), trace


# ---- steps ---------------------------------------------------------------------------

def render_prompt(pipeline, step, variant, scan):
    """The exact question appended to the Base for this step."""
    template = step.templates()[variant or '']
    body = re.sub(r'\{([A-Z][A-Za-z0-9_]*(?:\.[a-z_]+)?)\}', lambda m: claim(pipeline, scan, m.group(1)), template)
    return body.strip()


def _norm(text):
    text = text.replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    text = ' '.join(re.sub(r'[^\w\s\'".,;:()-]', ' ', text.casefold()).split())
    return re.sub(r'(\w)- (\w)', r'\1-\2', text)        # a word hyphenated across a line break, as one word


def _words(text):
    """A passage as its words, for matching quotes: case, punctuation and spacing don't count, and an ordinal split by
    a space ("26 th") is one word."""
    text = re.sub(r'\b(\d+)\s+(st|nd|rd|th)\b', r'\1\2', text.casefold())
    return re.findall(r'\w+', text)


# Elsewhere in the docket, a quote must be long enough that matching it says where it came from.
ELSEWHERE_MIN_WORDS = 5


def _quote_in(quote, text):
    """Whether a quote is in a passage. Its characters as written, or its words in order, where the passage may also
    have short numbers the quote leaves out: footnote markers printed in the middle of a sentence."""
    if _norm(quote) in _norm(text):
        return True
    words = _words(quote)
    if not words:
        return False
    pattern = r'(?: \d{1,3})* '.join(re.escape(w) for w in words)
    return re.search(rf'(?<!\S){pattern}(?!\S)', ' '.join(_words(text))) is not None


def _pages(docket):
    """Every (doc, page) of a docket, in order."""
    for d in getattr(docket, 'documents', []):
        for p in d.pages:
            yield d.n, p['page']


def verify_quotes(value, docket):
    """Mark each {"doc", "page", "quote"} in a step's answer as verified when the quote is on that page or runs onto
    the next. A quote of several words found instead on another page of the docket is verified there: its doc and
    page are corrected, and `cited` keeps where the answer said it was.

    Returns (value with "verified" added to each quote, checked, verified).
    """
    counts = {'checked': 0, 'verified': 0}

    def on_page(quote, doc, page, run_on=True):
        here = docket.page_text(doc, page) or ''
        following = docket.page_text(doc, page + 1) or '' if run_on else ''      # a quote may run onto it
        return _quote_in(quote, f'{here} {following}')

    def elsewhere(quote):
        pages = list(_pages(docket))
        return next(({'doc': d, 'page': p} for run_on in (False, True) for d, p in pages
                     if on_page(quote, d, p, run_on)), None)

    def walk(node):
        if isinstance(node, dict):
            if {'doc', 'page', 'quote'} <= set(node):
                quote = node['quote']
                cited = node.get('cited') or {'doc': node['doc'], 'page': node['page']}
                checked = {k: v for k, v in node.items() if k not in ('verified', 'cited')} | cited
                found = None
                if quote.strip() and on_page(quote, cited['doc'], cited['page']):
                    found = cited
                elif len(_words(quote)) >= ELSEWHERE_MIN_WORDS:
                    found = elsewhere(quote)
                counts['checked'] += 1
                counts['verified'] += found is not None
                if found is not None and found != cited:
                    return {**checked, **found, 'cited': cited, 'verified': True}
                return {**checked, 'verified': found is not None}
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(value), counts['checked'], counts['verified']


def settled_answers(pipeline, scan, results):
    """Every step's answer as the published facts will read it, for deciding whether to halt. Where a field falls
    back to the scan (the step answered "not stated" and the field keeps the scan's answer when unsure, or its quote
    didn't check out), the step's answer at that field's path becomes the scan's. A docket then stops only on an
    answer the facts will use."""
    answers = {sid: r['answer'] for sid, r in results.items() if r.get('answer') is not None}
    for f in pipeline.fields:
        if not (f.step and f.scan and f.path) or f.per_item or f.steps or f.step.id not in answers:
            continue
        fact = _resolve_one(f, scan, results)
        if fact['source'] == 'scan':
            answers[f.step.id] = {**answers[f.step.id], f.path: {'answer': fact['answer'], 'quotes': []}}
    return answers


def halts(step, answers):
    """Whether a step's answer stops the later steps (its halt_unless is false). `answers`: every answer so far."""
    if step.halt_unless is None:
        return False
    return not step.halt_unless.evaluate(E.Context(steps=answers))


def each_items(step, results):
    """The items a for-each step runs over: the earlier list's entries whose quotes check out, in order."""
    source, path = step.for_each
    listed = _at(results.get(source.id, {}).get('answer'), path)
    return [entry['answer'] for entry in listed if _quoted_ok(entry)] if isinstance(listed, list) else []


# ---- facts ---------------------------------------------------------------------------

def _at(value, path):
    for part in path.split('.'):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _quoted_ok(item, none_found=False):
    """A quoted answer counts when it is "not stated" (or "none found", where its type offers it), or has a
    verified quote."""
    unquoted = (NOT_STATED, NONE_FOUND) if none_found else (NOT_STATED,)
    return isinstance(item, dict) and 'answer' in item and (
        item['answer'] in unquoted or any(q.get('verified') for q in item.get('quotes', [])))


def _offers_none_found(step, path):
    """Whether a step's answer at `path` may be "none found" (a yes/no type that offers it)."""
    try:
        return bool(step and getattr(step.returns.at(path), 'none_found', False))
    except (KeyError, AttributeError):
        return False


def _settled(item, none_found):
    """A step's answer as a field records it: "none found", where offered, is a "no" that no passage shows."""
    return 'no' if none_found and item['answer'] == NONE_FOUND else item['answer']


def _scan_answer(scan, question):
    dist = scan.get(question.id, {})
    best = top(dist)
    return best, dist.get(best)


def resolve(pipeline, scan, steps, number=None, posted=None):
    """One settled value per field: the step's verified answer, else the scan's, else "not stated".

    `posted` maps each document's number in the docket to the day it was posted, for dates of the court's own
    documents (Field.document_date)."""
    answers = {sid: r.get('answer') for sid, r in steps.items() if r.get('answer') is not None}
    facts = {}
    for f in pipeline.fields:
        if f.from_docket:
            facts[f.id] = {'answer': f.from_docket(number) if number else NOT_STATED, 'quotes': [],
                           'source': f.lookup or 'docket number', 'probability': None, 'conflict': False}
        elif f.per_item:
            facts[f.id] = _resolve_each(f, steps)
        elif f.steps:
            facts[f.id] = _resolve_set(f, scan, steps)
        else:
            facts[f.id] = _resolve_one(f, scan, steps)
        if f.document_date:
            _correct_year(facts[f.id], posted or {})
        if f.not_stated_if is not None:
            trace = []
            if f.not_stated_if.evaluate(E.Context(scan=scan, thresholds=pipeline.thresholds, steps=answers,
                                                  trace=trace)):
                facts[f.id] = {'answer': NOT_STATED, 'quotes': [], 'source': 'rule', 'probability': None,
                               'conflict': False, 'note': f'not stated because {f.not_stated_if.text()}',
                               'overridden': facts[f.id]['answer']}
    return facts


def _correct_year(fact, posted):
    """A document dated a year before it was posted, give or take three days, had its year misprinted, such as a
    decision signed "January 5, 2015" and posted on January 5, 2016. Unless a quoted document was posted within
    two months after the date as stated, take the posting year."""
    stated = fact['answer']
    if not (isinstance(stated, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', stated)):
        return
    day = date.fromisoformat(stated)
    try:
        next_year = day.replace(year=day.year + 1)
    except ValueError:                                   # February 29
        return
    days = [date.fromisoformat(posted[q['doc']]) for q in fact['quotes']
            if q.get('verified') and posted.get(q.get('doc'))]
    if days and not any(0 <= (p - day).days <= 60 for p in days) and any(abs((p - next_year).days) <= 3 for p in days):
        fact.update(answer=next_year.isoformat(), stated=stated,
                    note=f'stated as {stated}, a year before the document was posted: the year is a misprint')


def _resolve_one(f, scan, steps):
    step_value = None
    if f.step and steps.get(f.step.id, {}).get('answer') is not None:
        step_value = _at(steps[f.step.id]['answer'], f.path)
    scan_answer, probability = _scan_answer(scan, f.scan) if f.scan else (None, None)
    fact = {'answer': NOT_STATED, 'quotes': [], 'source': 'none', 'probability': None, 'conflict': False}
    offered = _offers_none_found(f.step, f.path)
    if isinstance(f.type, ListOf) and isinstance(step_value, list):
        items = [{**i, 'ok': _quoted_ok(i)} for i in step_value]
        fact.update(answer=[i['answer'] for i in items if i['ok']], quotes=[q for i in items for q in i['quotes']],
                    source='step', dropped=sum(not i['ok'] for i in items))
    elif _quoted_ok(step_value, offered) and not (f.scan_if_unsure and step_value['answer'] == NOT_STATED
                                                   and scan_answer is not None):
        answer = _settled(step_value, offered)
        fact.update(answer=answer, quotes=step_value['quotes'], source='step')
        if answer != step_value['answer']:
            fact['note'] = 'none found: the documents show nothing of the kind'
        fact['conflict'] = scan_answer is not None and scan_answer != answer and answer != NOT_STATED
        if scan_answer is not None:
            fact['scan_answer'], fact['probability'] = scan_answer, probability
    elif isinstance(step_value, (str, int)) and not isinstance(step_value, bool):
        fact.update(answer=step_value, source='step')            # unquoted text, e.g. a description
    elif scan_answer is not None:
        fact.update(answer=scan_answer, source='scan', probability=probability)
        if isinstance(step_value, dict) and step_value.get('answer') == NOT_STATED:
            fact['note'] = 'the step answered "not stated", so the scan\'s answer stands'
        elif step_value is not None:
            fact['note'] = 'step answer not used: no verified quote'
    return fact


def _resolve_each(f, steps):
    """A field over a for-each step: per_item's entries for every item whose answer at `path` checks out."""
    result = steps.get(f.step.id, {})
    if result.get('answer') is None:
        return {'answer': NOT_STATED, 'quotes': [], 'source': 'none', 'probability': None, 'conflict': False}
    answer, quotes, dropped = [], [], 0
    for e in result['answer']['each']:
        quoted = _at(e['answer'], f.path)
        if _quoted_ok(quoted):
            answer += f.per_item(e['item'], e['answer'])
            quotes += quoted['quotes']
        else:
            dropped += 1
    return {'answer': answer, 'quotes': quotes, 'source': 'step', 'probability': None, 'conflict': False,
            'dropped': dropped, 'items': result.get('items'), 'asked': result.get('asked')}


def _set_scan_answer(f, scan, key):
    """A set item's answer from the scan: "yes" at even odds for a yes/no set, the most likely option for a
    choice set, and "not stated" when the field has no scan question."""
    dist = scan.get(f'{f.scan.id}.{key}', {}) if f.scan else {}
    if isinstance(f.scan, ChoiceSet):
        return top(dist) or NOT_STATED
    if isinstance(f.scan, YesNoSet):
        return 'yes' if dist.get('yes', 0) >= 0.5 else 'no'
    return NOT_STATED


def _unreached(step, voucher, path, scan):
    """Whether a step would have been skipped had the voucher step run and confirmed the scan's reading of its
    item: such as the result of a kind of standard the scan reads as not at issue."""
    if step is None or step.only_if is None or not voucher.set_item:
        return False
    question, item = voucher.set_item
    level = top(scan.get(f'{question.id}.{item}', {}))
    if level is None:
        return False
    ctx = E.Context(scan=scan, steps={voucher.id: {path: {'answer': level, 'quotes': []}}})
    return not step.only_if.evaluate(ctx)


def _resolve_set(f, scan, steps):
    """Each item from its own step when that step ran with a verified quote, else the scan's answer."""
    answer, quotes, sources, conflicts, none_found = {}, [], {}, [], []
    for key in (f.scan.items if f.scan else f.steps):
        scan_answer = _set_scan_answer(f, scan, key)
        step = f.steps.get(key)
        record = steps.get(step.id, {}) if step else {}
        value = record.get('answer')
        item = _at(value, f.path)
        if f.vouched_by:                      # a plain value resting on a quoted answer, in this step or an earlier one
            vouching = f.vouchers.get(key, step)
            unasked = not record or str(record.get('skipped', '')).startswith('condition')
            if f.if_skipped is not None and vouching is not None and vouching.id not in steps and unasked \
                    and _unreached(step, vouching, f.vouched_by, scan):
                answer[key], sources[key] = f.if_skipped, 'rule'     # no follow-up, and the scan's reading skips it
                continue
            voucher = _at(steps.get(vouching.id, {}).get('answer'), f.vouched_by) if vouching else None
            if item is None and f.if_skipped is not None and str(record.get('skipped', '')).startswith('condition'):
                item = f.if_skipped
            item = {'answer': item, 'quotes': voucher['quotes']} if item is not None and _quoted_ok(voucher) else None
        offered = _offers_none_found(step, f.path) and not f.vouched_by
        if _quoted_ok(item, offered):
            answer[key], sources[key] = _settled(item, offered), 'step'
            if answer[key] != item['answer']:
                none_found.append(key)
            quotes += item['quotes']
            if f.scan and answer[key] not in (scan_answer, NOT_STATED):
                conflicts.append(key)
        else:
            answer[key], sources[key] = scan_answer, ('scan' if f.scan else 'none')
    fact = {'answer': answer, 'quotes': quotes, 'source': sources, 'probability': None, 'conflict': bool(conflicts),
            'conflicts': conflicts}
    if none_found:
        fact['none_found'] = none_found          # items whose "no" rests on the documents showing nothing
    return fact


# ---- derive and row --------------------------------------------------------------------

def derive(pipeline, facts):
    derived = {}
    for d in pipeline.derives:
        values = {n.id: (facts[n.id]['answer'] if n.id in facts else derived.get(n.id)) for n in d.inputs}
        try:
            derived[d.id] = d.fn(values)
        except Exception as error:                     # a derive bug must not lose the docket
            derived[d.id] = {'error': f'{type(error).__name__}: {error}'}
    return derived


def row(pipeline, docket, facts, derived):
    """The flat research row: one column per field and derived value.

    When the docket is out of scope, every value outside the scope topic reads
    "out of scope": we did not study it, which is different from the documents
    being silent. Facts and derived values keep everything, for the trace.
    """
    in_scope = pipeline.in_scope is None or derived.get(pipeline.in_scope) is True
    out = {'docket': docket}
    for f in pipeline.fields:
        out[f.id] = facts[f.id]['answer'] if in_scope or f.topic == SCOPE else OUT_OF_SCOPE
    for d in pipeline.derives:
        out[d.id] = derived.get(d.id) if in_scope or d.topic == SCOPE else OUT_OF_SCOPE
    return out

import asyncio
from dataclasses import replace
from datetime import date
import json
import re

import pytest

from appeals import config
from appeals.codebook import build as build_pipeline
from appeals.graph.endpoints import FakeDecisions, FakeReasoning
from appeals.graph.run import Runner
from appeals.ingest import dockets
from appeals.ingest.listing import Entry
from appeals.release import guide, read, schema
from appeals.release.build import BuildError, build
from appeals.release.read import QueryError, Releases
from appeals.store import Store

PAGE = """STATE OF VERMONT
SUPERIOR COURT                                   ENVIRONMENTAL DIVISION
                                                 Docket No. {dockets}
In re {title}
The Town of Stowe Development Review Board approved a {units}-unit residential building. Neighbors appealed the
approval to this Court. The appeal is heard de novo. This concludes the matter before the Court."""
DOCS = [('a', '12-1-20 Vtec', 'Maple Street Duplex', 2, date(2020, 6, 1)),
        ('b', '12-1-20 Vtec\n                                                 13-1-20 Vtec', 'Maple Street Joint', 2,
         date(2020, 9, 1)),
        ('c', '25-ENV-00114', 'Elm Street Apartments', 12, date(2025, 3, 1))]


def _store(tmp_path):
    store = Store(tmp_path / 'test.sqlite')
    for n, (key, numbers, title, units, posted) in enumerate(DOCS):
        sha = key * 64
        store.add_document(sha, 100, 1)
        store.add_download(f'https://example/media/{n}', f'https://example/{key}.pdf', sha, None)
        store.add_listing_entries([Entry('snap', 0, n, f'https://example/media/{n}', title, posted, 'Environmental',
                                         numbers.split()[0] + ' Vtec')])
        store.add_pages([(sha, 1, PAGE.format(dockets=numbers, title=title, units=units), 'native', 'usable', '',
                          'test')])
    dockets.assign_all(store, log=lambda *_: None)
    return store


def _run(store, tmp_path, tags=()):
    settings = replace(config.load(), data=tmp_path, budget_usd=1.0)
    runner = Runner(build_pipeline(settings.thresholds), store, settings, FakeDecisions(), FakeReasoning(),
                    log=lambda *_: None)
    numbers = [r['number'] for r in dockets.list_dockets(store)]
    return asyncio.run(runner.run(numbers, workers=2, tags=list(tags)))


def _into_scope(store, run_id, numbers):
    """Mark dockets in scope, since the fake models leave every docket out: their other answers stay out of scope,
    so they read as not stated."""
    for number in numbers:
        key = store.value("SELECT key FROM run_records WHERE run_id = ? AND node = 'row' AND docket = ?",
                          (run_id, number))
        row = json.loads(store.value('SELECT value FROM node_records WHERE key = ?', (key,)))
        row['in_scope'] = True
        store.db.execute('UPDATE node_records SET value = ? WHERE key = ?', (json.dumps(row), key))


@pytest.fixture
def released(tmp_path):
    store = _store(tmp_path)
    run_id = _run(store, tmp_path)
    _into_scope(store, run_id, ['12-1-20 Vtec', '13-1-20 Vtec'])
    releases = Releases(tmp_path / 'releases')
    meta = build(store, run_id, releases.root, test=True, version='v9.9.9', log=lambda *_: None)
    releases.publish(meta['id'])
    return store, run_id, releases, releases.current()


# ---- layout ---------------------------------------------------------------------------

def test_every_value_type_has_a_place_in_the_tables():
    yes_no = {'type': 'one of', 'options': {'yes': '', 'no': ''}}
    nodes = [
        {'id': 'kind', 'kind': 'field', 'topic': 'filing', 'value_type': yes_no},
        {'id': 'when', 'kind': 'field', 'topic': 'filing', 'value_type': {'type': 'date'}},
        {'id': 'items', 'kind': 'field', 'topic': 'filing', 'value_type': {'type': 'record', 'fields': {'x': yes_no, 'y': yes_no}}},
        {'id': 'people', 'kind': 'field', 'topic': 'appellants', 'value_type': {
            'type': 'list', 'not_stated': True, 'item': {'type': 'record', 'fields': {'name': {'type': 'name'},
                                                                                     'role': yes_no}}}},
        {'id': 'D', 'kind': 'derive', 'topic': 'court', 'value_type': {'type': 'record', 'fields': {
            'days': {'type': 'count'}, 'start': {'type': 'or not stated', 'value': {'type': 'record', 'fields': {
                'date': {'type': 'date'}}}}, 'mix': {'type': 'counts by', 'options': {'a': '', 'b': ''}}}}},
        {'id': 'closed', 'kind': 'derive', 'topic': 'court', 'value_type': {'type': 'day'}},
    ]
    layout = schema.layout({'nodes': nodes})
    assert [c.name for c in layout.wide] == ['kind', 'when', 'when_precision', 'people_count', 'D_days',
                                             'D_start_date', 'D_start_date_precision', 'closed']
    assert layout.wide[-1].sql == 'DATE' and schema.cell(layout.wide[-1], 'not stated') is None
    assert [(t.name, t.form, [c.name for c in t.columns]) for t in layout.tables] == [
        ('items', 'set', ['item', 'answer']), ('people', 'list', ['ordinal', 'name', 'role']),
        ('D_mix', 'counts', ['option', 'count'])]
    value = {'days': 'not stated', 'start': 'not stated', 'mix': {'a': 2}}
    assert [schema.cell(c, value) for c in layout.wide[4:7]] == [None, None, None]
    assert schema.cell(layout.wide[1], '2020-06') == '2020-06' and schema.cell(layout.wide[2], '2020-06') == 'month'
    assert schema.long_rows(layout.tables[1], 'd', 'not stated') == []
    assert schema.long_rows(layout.tables[1], 'd', [{'name': 'Ann', 'role': 'yes'}]) == [('d', 1, 'Ann', 'yes')]


def test_a_type_without_a_rule_or_a_name_used_twice_stops_the_layout():
    with pytest.raises(schema.LayoutError, match='no release rule'):
        schema.layout({'nodes': [{'id': 'x', 'kind': 'field', 'topic': 'filing', 'value_type': {'type': 'mystery'}}]})
    with pytest.raises(schema.LayoutError, match='used twice'):
        schema.layout({'nodes': [{'id': 'in_scope', 'kind': 'field', 'topic': 'filing', 'value_type': {'type': 'count'}}]})


def test_the_current_codebook_lays_out():
    pipeline = build_pipeline(config.load().thresholds)
    layout = schema.layout(pipeline.describe())
    nodes = {c.node for _, c in layout.columns()} | {t.node for t in layout.tables}
    assert pipeline.in_scope not in nodes                  # it is the fixed all_dockets.in_scope column
    assert nodes | {pipeline.in_scope} == {n.id for n in [*pipeline.fields, *pipeline.derives]}


# ---- building -------------------------------------------------------------------------

def test_a_release_describes_every_column(released):
    store, run_id, releases, release = released
    meta = release.meta
    assert meta['internal']['run']['id'] == run_id and meta['version'] == 'v9.9.9'
    assert meta['population'] == {'dockets': 3, 'in_scope': 2, 'out_of_scope': 1, 'not_determined': 0}
    described = {(t['name'], c['name']) for t in meta['tables'] for c in t['columns']}
    tables = [r[0] for r in release.data.execute('SHOW TABLES').fetchall()]
    assert set(tables) == {t['name'] for t in meta['tables']}
    for table in tables:
        actual = [r[0] for r in release.data.execute(f'DESCRIBE "{table}"').fetchall()]
        assert {(table, c) for c in actual} == {(n, c) for n, c in described if n == table}, table
    assert 'answers' not in meta                   # no built-in research questions: the data is for any question
    assert all(meta['about'][k] for k in ('description', 'conventions', 'method', 'reliability'))
    links = release.query('SELECT docket, linked_docket FROM docket_links ORDER BY 1')['rows']
    assert links == [['12-1-20 Vtec', '13-1-20 Vtec'], ['13-1-20 Vtec', '12-1-20 Vtec']]


def test_tables_hold_appeals_in_scope_unless_named_all(released):
    *_, release = released
    count = lambda sql: release.query(sql)['rows'][0][0]
    assert count('SELECT count(*) FROM appeals') == 2 and count('SELECT count(*) FROM all_dockets') == 3
    assert count('SELECT count(*) FROM documents') == 3 and count('SELECT count(*) FROM all_documents') == 4
    assert count("SELECT count(*) FROM documents WHERE docket = '25-ENV-00114'") == 0
    columns = lambda table: {r[0] for r in release.data.execute(f'DESCRIBE {table}').fetchall()}
    assert 'in_scope' not in columns('appeals') and 'court_result' not in columns('all_dockets')
    assert {'proceeding', 'housing_use'} <= columns('all_dockets') & columns('appeals')


def test_a_release_lists_every_case_in_the_courts_index(released):
    *_, release = released
    rows = lambda sql: release.query(sql)['rows']  # noqa: E731
    assert rows('SELECT count(*) FROM court_cases')[0][0] > 2000
    assert rows("SELECT filed, closed, closure, published, in_scope FROM court_cases WHERE docket = '25-ENV-00114'") \
        == [['2025-11-10', '2026-07-06', 'without a trial', True, False]]
    assert rows("SELECT published, in_scope FROM court_cases WHERE docket = '1-1-10 Vtec'") == [[False, None]]


def test_a_run_made_with_another_copy_of_the_court_index_is_refused(tmp_path, monkeypatch):
    from appeals.codebook import court
    store = _store(tmp_path)
    run_id = _run(store, tmp_path)
    monkeypatch.setattr(court, 'DIGEST', '0' * 16)
    with pytest.raises(BuildError, match='court index has changed'):
        build(store, run_id, tmp_path / 'releases', test=True, log=lambda *_: None)


def test_a_release_publishes_answers_not_how_they_were_settled(released):
    *_, run_id, releases, release = released
    with pytest.raises(QueryError):
        release.query('SELECT * FROM confidence')
    served = json.dumps([guide.overview(release), guide.describe(release), guide.describe(release, 'appeals'),
                         guide.describe(release, 'all_dockets'), release.docket(['12-1-20 Vtec', '25-ENV-00114'])])
    for word in ('scan', 'probabilit', 'verified', 'threshold', 'graph', 'commit', 'how_settled', '"node"',
                 release.id, run_id):
        assert word not in served, word


def test_test_runs_need_test_and_releases_are_never_overwritten(tmp_path):
    store = _store(tmp_path)
    run_id = _run(store, tmp_path, tags=['scratch'])
    with pytest.raises(BuildError, match='tagged scratch.*fake models'):
        build(store, run_id, tmp_path / 'releases', log=lambda *_: None)
    first = build(store, run_id, tmp_path / 'releases', test=True, version='v0.0.1', log=lambda *_: None)
    Releases(tmp_path / 'releases').publish(first['id'])
    second = build(store, run_id, tmp_path / 'releases', test=True, version='v0.0.2', log=lambda *_: None)
    assert second['id'] != first['id'] and second['previous'] == first['id']
    assert second['changes']['since'] == 'v0.0.1' and second['changes']['columns_added'] == []
    assert 'only the data is new' in second['changes']['summary']
    assert {r['id'] for r in Releases(tmp_path / 'releases').summaries()} == {first['id'], second['id']}


def test_a_value_that_breaks_its_declared_type_stops_the_build(tmp_path):
    store = _store(tmp_path)
    run_id = _run(store, tmp_path)
    key = store.value("SELECT key FROM run_records WHERE run_id = ? AND node = 'row' LIMIT 1", (run_id,))
    row = json.loads(store.value('SELECT value FROM node_records WHERE key = ?', (key,)))
    row['in_scope'] = 'yes'
    store.db.execute('UPDATE node_records SET value = ? WHERE key = ?', (json.dumps(row), key))
    with pytest.raises(BuildError, match='in_scope'):
        build(store, run_id, tmp_path / 'releases', test=True, log=lambda *_: None)


def test_a_changed_file_is_refused(released):
    *_, release = released
    with open(release.folder / 'evidence.duckdb', 'ab') as f:
        f.write(b'x')
    with pytest.raises(ValueError, match='does not match'):
        read.Release(release.folder)


# ---- reading --------------------------------------------------------------------------

@pytest.mark.parametrize('sql', [
    "SELECT * FROM read_csv('/etc/passwd')", 'SELECT 1; SELECT 2', 'DROP TABLE appeals', "ATTACH 'x.db' AS x",
    'SELECT * FROM quotes', "COPY appeals TO 'x.csv'", 'INSTALL httpfs', "SET memory_limit = '8GB'", ''])
def test_queries_read_only_the_release(released, sql):
    *_, release = released
    with pytest.raises(QueryError):
        release.query(sql)


def test_queries_are_bounded(released, monkeypatch):
    *_, release = released
    assert release.query('SELECT * FROM range(50)', max_rows=10)['truncation_reason'] == 'row limit'
    monkeypatch.setitem(read.LIMITS, 'seconds', 0.2)
    with pytest.raises(QueryError, match='longer than'):
        release.query('SELECT count(*) FROM range(10000000000) a, range(1000) b')


def test_docket_returns_quotes_for_a_few_dockets_only(released):
    *_, release = released
    out = release.docket(['12-1-20 Vtec', 'nope', '25-ENV-00114'], fields=['duration'])
    appeal, missing, other = out['dockets']
    assert out['version'] == 'v9.9.9' and appeal['found'] and appeal['in_scope'] and not missing['found']
    assert set(appeal['answers']) >= {'docket', 'documents', 'duration_kind', 'duration_days_min'}
    assert 'court_result' not in appeal['answers']
    assert {'quotes', 'documents', 'linked_dockets', 'lists'} <= set(appeal)
    assert appeal['documents'][0]['url'] == 'https://example/a.pdf'
    assert appeal['linked_dockets'] == [{'linked_docket': '13-1-20 Vtec', 'shared_documents': 1,
                                         'linked_in_scope': True}]
    assert other['in_scope'] is False and 'not an appeal' in other['note'] and 'lists' not in other
    assert 'duration_days_min' not in other['answers'] and other['documents']
    with pytest.raises(QueryError):
        release.docket([f'd{i}' for i in range(11)])


def test_the_guide_describes_the_data_by_version_and_date(released):
    *_, releases, release = released
    o = guide.overview(release, releases.current_id())
    assert o['data']['version'] == 'v9.9.9' and o['data']['current'] and o['data']['built'] == release.built
    assert o['coverage'] == {'appeals_in_scope': 2, 'dockets_read': 3, 'out_of_scope': 1}
    assert o['how_it_was_made'] and o['how_reliable'] and o['conventions'] and 'research_questions' not in o
    assert [t['name'] for t in o['out_of_scope_tables']] == ['all_dockets', 'all_documents', 'all_docket_links',
                                                             'court_cases']
    assert 'all_dockets' not in {t['name'] for t in o['tables']}
    assert guide.describe(release, 'court_result')['columns'][0]['options']
    duration = guide.describe(release, 'duration')['columns']                # a field's notes, once
    assert len(duration[0]['notes']) > 1 and all(c['notes'] == [f'The notes on {duration[0]["name"]} cover this '
                                                               'column too.'] for c in duration[1:])
    assert {c['type'] for c in duration if c['name'].endswith(('_earliest', '_latest'))} == {'DATE'}
    assert 'index' in guide.describe(release)
    assert guide.describe(release, 'The court\'s decision')['columns']        # a topic
    assert {c['table'] for c in guide.describe(release, 'proceeding')['columns']} == {'appeals'}
    assert {c['table'] for c in guide.describe(release, 'all_dockets')['columns']} == {'all_dockets'}


def test_a_docket_is_found_by_the_address_of_its_page(released):
    *_, releases, release = released
    assert read.docket_slug('134-7-04 Vtec') == '134-7-04-vtec' and read.docket_slug('25-ENV-00114') == '25-env-00114'
    assert release.find_docket('12-1-20-vtec') == '12-1-20 Vtec' and release.find_docket('12-1-20 VTEC') == '12-1-20 Vtec'
    assert release.find_docket('nope') is None
    assert releases.by_version('v9.9.9').id == release.id and releases.by_version('9.9.9').id == release.id
    assert releases.by_version('v1.0.0') is None


def test_appeals_carry_their_page_text_and_others_do_not(released):
    *_, release = released
    assert release.has_pages()
    doc = release.document('12-1-20 Vtec', 1)
    assert doc['url'] == 'https://example/a.pdf' and 'Maple Street Duplex' in doc['text'][0]['text']
    assert release.document('25-ENV-00114', 1)['text'] == []                  # out of scope: no page text
    assert release.document('12-1-20 Vtec', 9) is None
    with pytest.raises(QueryError, match='pages'):                          # page text never reaches SQL
        release.query('SELECT * FROM pages')


def test_a_docket_page_reads_as_plain_facts(released):
    from appeals.release import view
    *_, releases, release = released
    page = view.docket_page(release, '12-1-20 Vtec', releases.current_id(), 'https://example.org/appeals')
    assert page['found'] and page['current'] and page['in_scope'] is True and page['title'] == 'Maple Street Duplex'
    assert page['address'] == 'https://example.org/appeals/v9.9.9/12-1-20-vtec'
    assert [s['topic'] for s in page['sections']] == [t for t in release.meta['about']['topics']
                                                      if t in {s['topic'] for s in page['sections']}]
    items = [i for s in page['sections'] for i in s['items']]
    assert {'proceeding', 'court_result', 'duration', 'appellants'} <= {i['field'] for i in items}
    assert all(i['value'] for i in items if 'kind' not in i)                 # every fact reads as something
    assert not any(i['field'].endswith('_count') for i in items)            # lists show instead of their counts
    assert page['documents'][0]['document'] == 1 and page['timeline'][0]['kind'] == 'document'
    assert page['linked'] == [{'linked_docket': '13-1-20 Vtec', 'shared_documents': 1, 'linked_in_scope': True,
                               'slug': '13-1-20-vtec'}]
    other = view.docket_page(release, '25-ENV-00114', releases.current_id())
    assert other['in_scope'] is False and other['note'] and {s['topic'] for s in other['sections']} == {'Scope'}
    assert view.say_date('2007-07-18') == 'July 18, 2007' and view.say_date('2004-06', 'month') == 'June 2004'
    listed = view.appeals_list(release)
    assert {a['slug'] for a in listed['appeals']} == {'12-1-20-vtec', '13-1-20-vtec'}


def test_each_kind_of_duration_reads_as_a_sentence():
    from appeals.release import view

    class Labels:
        columns = {}

        def column_label(self, name):
            return name.replace('_', ' ')

    def said(kind, low, high, end=('2026-04-02', '2026-04-22')):
        answers = {'duration_kind': kind, 'duration_days_min': low, 'duration_days_max': high,
                   'duration_start_earliest': '2025-10-07', 'duration_start_latest': '2025-10-07',
                   'duration_start_earliest_from': 'court_filed', 'duration_start_latest_from': 'court_filed',
                   'duration_end_earliest': end[0], 'duration_end_latest': end[1],
                   'duration_end_earliest_from': 'latest_order_date', 'duration_end_latest_from': 'court_closed'}
        return view._duration(Labels(), answers)

    assert said('between', 177, 197)['value'] == '177 to 197 days (about 6 months)'
    assert said('between', 300, 400)['value'] == '300 to 400 days (about 10 months to 1 year)'
    assert said('exact', 293, 293)['value'] == '293 days (about 10 months)'
    assert said('at least', 798, None, (None, None))['value'].startswith('At least 798 days')
    at_most = said('at most', None, 120, (None, '2017-02-08'))
    assert at_most['value'] == 'At most 120 days (about 4 months)' and at_most['days'] == 120
    assert at_most['detail'].endswith('to no later than February 8, 2017 (court closed).')


def _span_answers(**changes):
    answers = {'duration_kind': 'between', 'duration_start_earliest': '2025-10-07', 'duration_start_latest': '2025-10-07',
               'duration_start_earliest_from': 'court_filed', 'duration_end_earliest': '2026-04-02',
               'duration_end_latest': '2026-04-22', 'duration_end_latest_from': 'court_closed',
               'latest_order_date': '2026-04-02', 'court_closed': '2026-04-22'}
    return {**answers, **changes}


def test_the_duration_is_drawn_on_a_calendar_with_where_each_end_comes_from():
    from appeals.release.view import _span
    span = _span(_span_answers(), [{'posted': '2026-04-02'}])
    assert span['axis'] == ['2025-01-01', '2027-01-01'] and span['posted'] == ['2026-04-02']
    assert span['band'] == {'kind': 'between', 'start': ['2025-10-07', '2025-10-07'], 'end': ['2026-04-02', '2026-04-22']}
    assert [(m['label'], m['role']) for m in span['marks']] == [
        ('Appeal filed', 'start'), ('Last published ruling', 'open'), ('Court closed the case', 'closed')]
    assert span['caption'].startswith("Filed on October 7, 2025 (the court's case index); no final decision was "
                                      'published, so it ended sometime between the last published ruling (April 2, 2026)')

    month = _span(_span_answers(duration_kind='exact', duration_start_earliest='2004-07-01',
                                duration_start_latest='2004-07-31', duration_start_earliest_from='docket_filing',
                                duration_end_earliest='2007-07-18', duration_end_latest='2007-07-18',
                                final_decision_date='2007-07-18', latest_order_date=None, court_closed=None), [])
    assert month['marks'][0] == {'date': '2004-07-01', 'to': '2004-07-31', 'label': 'Filed in July 2004', 'role': 'start'}
    assert month['caption'] == ('Filed sometime in July 2004 (the docket number gives the month, not the day); it '
                                'ended at the first final decision, on July 18, 2007.')

    late = _span(_span_answers(duration_kind='at most', duration_start_earliest='2016-10-11',
                               duration_start_latest='2016-10-11', duration_end_earliest=None,
                               duration_end_latest='2017-02-08', final_decision_date='2024-10-15',
                               latest_order_date=None, court_closed='2017-02-08'), [])
    assert ('Ruling dated after the case closed', 'not_end') in [(m['label'], m['role']) for m in late['marks']]
    assert "came 8 years after the court closed the case on February 8, 2017" in late['caption']

    open_end = _span(_span_answers(duration_kind='at least', duration_start_earliest='1999-05-21',
                                   duration_start_latest='1999-05-21', duration_start_earliest_from='town_decision_date',
                                   town_decision_date='1999-05-21', duration_end_latest=None,
                                   duration_end_latest_from=None, duration_end_earliest='2001-07-27',
                                   latest_order_date='2001-07-27', court_closed=None), [])
    assert open_end['axis'] == ['1999-01-01', '2003-01-01']                  # a year of room for the open end
    assert open_end['marks'][0]['role'] == 'start' and "index starts in 2010" in open_end['caption']
    assert _span(_span_answers(duration_kind='unknown'), []) is None
    assert _span({'duration_kind': 'exact', 'duration_days': 100}, []) is None   # a release before range ends


def test_a_release_is_built_on_a_day_in_vermont():
    assert read.built_on('2026-10-19T03:30:00+00:00') == 'October 18, 2026'
    assert read.built_on('2026-10-19T05:51:52+00:00') == 'October 19, 2026'


# ---- serving --------------------------------------------------------------------------

def test_the_mcp_tools_answer_over_the_current_release(released):
    from mcp.shared.memory import create_connected_server_and_client_session
    from appeals.site.mcp import make_server
    *_, releases, release = released

    async def go():
        server = make_server(releases)
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            overview = (await client.call_tool('overview', {})).structuredContent
            counted = (await client.call_tool('query', {'sql': 'SELECT count(*) FROM appeals'})).structuredContent
            refused = await client.call_tool('query', {'sql': "SELECT * FROM read_csv('/etc/passwd')"})
            return tools, overview, counted, refused

    tools, overview, counted, refused = asyncio.run(go())
    assert tools == {'overview', 'describe', 'query', 'docket'}
    assert overview['data'] == {'version': 'v9.9.9', 'built': release.built}
    assert counted['rows'] == [[2]] and counted['version'] == 'v9.9.9' and refused.isError
    assert 'web_pages' not in overview                                       # no address known over a pipe


def test_the_mcp_tools_link_each_docket_to_its_page(released):
    from mcp.shared.memory import create_connected_server_and_client_session
    from appeals.site.mcp import make_server
    *_, releases, release = released

    async def go():
        server = make_server(releases, site_url='https://example.org/appeals')
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            overview = (await client.call_tool('overview', {})).structuredContent
            found = (await client.call_tool('docket', {'dockets': ['12-1-20 Vtec', 'nope']})).structuredContent
            return overview, found

    overview, found = asyncio.run(go())
    assert overview['web_pages']['appeal_page'] == 'https://example.org/appeals/v9.9.9/<docket>'
    appeal, missing = found['dockets']
    assert appeal['page_url'] == 'https://example.org/appeals/v9.9.9/12-1-20-vtec' and 'page_url' not in missing


def test_the_site_serves_everything_under_its_base_path(released):
    from starlette.testclient import TestClient
    from appeals.site.app import make_app
    *_, releases, release = released
    app = make_app(releases, '/appeals', 'Test', allowed_hosts=['testserver'])
    initialize = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '0'}}}
    headers = {'Accept': 'application/json, text/event-stream'}
    with TestClient(app) as client:
        assert client.get('/appeals/healthz').json()['current_release'] == release.id
        assert 'Test' in client.get('/appeals/').text
        assert client.get('/appeals', follow_redirects=False).status_code == 307
        assert client.get('/appeals/healthz').json()['current_version'] == 'v9.9.9'
        assert client.get(f'/appeals/api/releases/{release.id}').json()['data']['current']
        assert client.get('/appeals/api/releases').json() == [
            {'id': release.id, 'version': 'v9.9.9', 'built': release.built, 'current': True,
             'population': release.meta['population']}]
        assert client.get(f'/appeals/api/releases/{release.id}/explain').status_code == 404
        assert client.get('/appeals/api/releases/000000000000').status_code == 404
        answer = client.post('/appeals/mcp', json=initialize, headers=headers, follow_redirects=False)
        assert answer.status_code == 200 and answer.json()['result']['serverInfo']['name'] == 'Test'
        refused = client.post('/appeals/mcp', json=initialize, headers={**headers, 'Host': 'elsewhere.example'})
        assert refused.status_code == 421


def test_each_appeal_has_a_page_by_version(released):
    from starlette.testclient import TestClient
    from appeals.site.app import make_app
    *_, releases, release = released
    with TestClient(make_app(releases, '/appeals', 'Test', public_url='https://example.org')) as client:
        page = client.get('/appeals/v9.9.9/12-1-20-vtec')
        assert page.status_code == 200 and '<title>12-1-20 Vtec' in page.text and '{{' not in page.text
        data = json.loads(re.search(r'id="page-data" type="application/json">(.*?)</script>', page.text).group(1))
        assert data['address'] == 'https://example.org/appeals/v9.9.9/12-1-20-vtec'
        assert 'data-site="https://example.org/appeals"' in page.text                # links name the public address
        assert 'data-site="https://example.org/appeals"' in client.get('/appeals/').text
        assert client.get('/appeals/v9.9.9/12-1-20%20Vtec').status_code == 200
        assert client.get('/appeals/v9.9.9/nope').status_code == 404
        assert client.get('/appeals/v1.2.3/12-1-20-vtec').status_code == 404
        latest = client.get('/appeals/latest/12-1-20-vtec', follow_redirects=False)
        assert latest.status_code == 307 and latest.headers['location'] == '/appeals/v9.9.9/12-1-20-vtec'
        assert client.get('/appeals/v9.9.9/').status_code == 200
        assert len(client.get('/appeals/api/versions/v9.9.9/appeals').json()['appeals']) == 2
        doc = client.get('/appeals/api/versions/v9.9.9/dockets/12-1-20-vtec/documents/1').json()
        assert doc['text'][0]['page'] == 1
        assert client.get('/appeals/api/versions/v9.9.9/dockets/12-1-20-vtec/documents/x').status_code == 404


def test_the_landing_page_and_its_files_respect_the_base_path(tmp_path):
    from starlette.testclient import TestClient
    from appeals.site.app import make_app
    releases = Releases(tmp_path / 'releases')                  # nothing published yet
    for base in ('/appeals', ''):
        with TestClient(make_app(releases, base, 'Test')) as client:
            page = client.get(f'{base}/').text
            assert '{{' not in page and 'role="tablist"' in page
            assert re.search(rf'src="{base}/static/site\.js\?v=\w+" data-base="{base}"', page)
            for name in ('site.js', 'site.css'):
                assert client.get(f'{base}/static/{name}').status_code == 200
            assert client.get(f'{base}/healthz').json()['current_release'] is None    # the page then says data is coming
            assert client.get(f'{base}/api/releases').json() == []


def test_releases_carry_tags_and_can_be_deleted_except_the_current_one(tmp_path):
    store = _store(tmp_path)
    run_id = _run(store, tmp_path)
    releases = Releases(tmp_path / 'releases')
    kept = build(store, run_id, releases.root, test=True, tags=['preview'], log=lambda *_: None)
    other = build(store, run_id, releases.root, test=True, log=lambda *_: None)
    assert kept['tags'] == ['preview', 'test'] and other['tags'] == ['test']
    assert [r['id'] for r in releases.summaries(tag='preview')] == [kept['id']]
    releases.publish(kept['id'])
    releases.get(other['id'])                              # open, as a running server would hold it
    with pytest.raises(ValueError, match='is current'):
        releases.delete([kept['id']])
    releases.delete([other['id']])
    assert releases.ids() == [kept['id']] and releases.get(other['id']) is None


def test_a_password_guards_the_dashboard_but_not_mcp(released, monkeypatch):
    from starlette.testclient import TestClient
    from appeals.site import auth
    from appeals.site.app import make_app
    monkeypatch.setattr(auth, 'WRONG_PASSWORD_DELAY', 0)
    *_, releases, release = released
    app = make_app(releases, '/appeals', 'Test', allowed_hosts=['testserver'], password='open sesame')
    with TestClient(app) as client:
        for path in ('/appeals/', '/appeals/api/releases', f'/appeals/api/releases/{release.id}'):
            answer = client.get(path, follow_redirects=False)
            assert answer.status_code == 303 and answer.headers['location'] == '/appeals/login'
        assert client.get('/appeals/healthz').status_code == 200
        assert client.post('/appeals/mcp', json={}, headers={'Accept': 'application/json, text/event-stream'}
                           ).status_code != 303
        assert 'Wrong password' in client.post('/appeals/login', data={'password': 'nope'}).text
        assert 'appeals_site' not in client.cookies
        answer = client.post('/appeals/login', data={'password': 'open sesame'}, follow_redirects=False)
        assert answer.status_code == 303 and 'Max-Age=2592000' in answer.headers['set-cookie']
        assert client.get('/appeals/api/releases').status_code == 200
        assert 'Max-Age=2592000' in client.get('/appeals/').headers['set-cookie']      # renewed on each visit
    assert make_app(releases, '/appeals', 'Test', password='').__class__.__name__ == 'Starlette'


def test_a_release_in_an_older_format_is_listed_but_never_served(released):
    *_, releases, release = released
    meta = json.loads((release.folder / 'release.json').read_text())
    old = releases.root / '0123456789ab'
    old.mkdir()
    (old / 'release.json').write_text(json.dumps({**meta, 'id': '0123456789ab', 'format': 'appeals-release-1'}))
    assert releases.get('0123456789ab') is None
    assert [r['servable'] for r in releases.summaries() if r['id'] == '0123456789ab'] == [False]
    with pytest.raises(ValueError, match='format'):
        releases.publish('0123456789ab')

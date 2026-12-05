import assert from 'node:assert/strict';
import test from 'node:test';
import { register, summarizeTask, modelCandidates } from '../claude/register.js';
import { mkdtempSync, readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const SCRIPTS = new URL('.', import.meta.url).pathname;
const HELPER = '/test/plugin/skills/jev/scripts/claude_route.py';

// Runs the real receipt helper with a private state directory and no API key.
function python(args, stdin, state, env = {}) {
  const run = spawnSync('python3', args, { cwd: SCRIPTS, input: stdin, encoding: 'utf8',
    env: { ...process.env, JEV_API_KEY: '', CLAUDE_CODE_SESSION_ID: '', JEV_CLAUDE_STATE_DIR: state, ...env } });
  return { exitCode: run.status, stdout: run.stdout, stderr: run.stderr };
}

function host(options = {}) {
  const hooks = new Map();
  const matchers = new Map();
  const calls = { processes: [], claims: [], logs: [], commands: [], env: 0, configs: 0, sleeps: [] };
  const state = options.state ?? mkdtempSync(join(tmpdir(), 'jev-claude-test-'));
  let rows = options.rows ?? [{ key: 'model', kind: 'choice', isLocked: false,
    options: ['default', 'sonnet', 'opus', 'haiku', 'best', 'opusplan', 'opus[1m]'] }];
  let key = options.key === undefined ? 'synthetic-test-key' : options.key;
  const store = options.store ?? new Map();
  let session = options.session ?? 'session-a';
  const $ = {
    plugin: { root: '/test/plugin' },
    session: { id: async () => session },
    // The plugin store outlives sessions; hosts that share one Map stand for later sessions.
    store: {
      get: async name => { if (options.storeFails) throw new Error('store unavailable'); return store.get(name); },
      set: async (name, value) => {
        if (options.storeFails) throw new Error('store unavailable');
        store.set(name, JSON.parse(JSON.stringify(value)));
      },
    },
    env: { get: async name => {
      if (name === 'CLAUDE_CODE_EFFORT_LEVEL') return options.effortEnv;
      assert.equal(name, 'JEV_API_KEY'); calls.env++; return key;
    } },
    clock: { sleep: ms => { calls.sleeps.push(ms); return options.sleep ? options.sleep(ms) : new Promise(() => {}); } },
    command: { register: async spec => { calls.commands.push(spec); }, list: async () => options.commands ?? [] },
    config: { list: async () => { calls.configs++; return rows; } },
    settings: { read: async () => options.settings ?? {} },
    ui: { log: text => { calls.logs.push(text); } },
    process: { run: async (argv, init) => {
      if (argv[1] === HELPER) {
        calls.claims.push({ argv, init });
        return options.claim ? options.claim(argv, init) : python(['claude_route.py', ...argv.slice(2)], init.stdin, state);
      }
      calls.processes.push({ argv, init });
      if (options.process) return options.process(argv, init);
      const candidates = JSON.parse(init.stdin).decisions.subagent;
      const selected = candidates.find(item => item.model === (options.choice ?? 'haiku')
        && (options.effort === undefined || item.effort === options.effort));
      return { exitCode: 0, stderr: '', stdout: JSON.stringify({ status: 'recommended',
        decisions: { subagent: { choice: selected.id, model: selected.model, effort: selected.effort,
          confidence: 0.9 } } }) };
    } },
  };
  register((name, matcher, hook) => {
    if (typeof matcher === 'function') { hook = matcher; matcher = {}; }
    matchers.set(name, matcher);
    assert.ok(!hooks.has(name)); hooks.set(name, hook); return { catch() {} };
  });
  let started = false;
  const event = (name, e, next = async input => input) => {
    if (name === 'session.start') started = true;
    // A /clear goes on under a new session id and fires no session.start.
    if (name === 'session.end' && e.reason !== 'clear') started = false;
    const matches = Object.entries(matchers.get(name) ?? {}).every(([field, expected]) =>
      Array.isArray(expected) ? expected.includes(e[field])
        : expected instanceof RegExp ? expected.test(e[field]) : e[field] === expected);
    return hooks.has(name) && matches ? hooks.get(name)($, e, next) : next(e);
  };
  const command = async (args, origin = 'composer', name = 'jev') => {
    if (!started) await event('session.start', {});
    return event('command.run', { command: name, args, origin: { kind: origin } });
  };
  return { $, hooks, calls, event, command, state, store, get session() { return session; },
    moveTo: value => { session = value; }, rows: value => { rows = value; }, key: value => { key = value; } };
}

// The agent's begin step: the real helper with a stubbed router answer or failure.
function prepare(h, { original = { model: null, effort: null }, answer, error, skip, subagent = [
  { id: 'fast', model: 'haiku', effort: 'low', description: 'Fast child' },
  { id: 'deep', model: 'opus', effort: 'high', description: 'Deep child' }] } = {}) {
  const skills = [{ id: 'testing', description: 'Write behavioral tests' }];
  const decisions = skip ? { skill: skills } : { skill: skills, subagent };
  const stub = error ? { error } : { status: 'recommended', host: 'Claude Code', router_model: 'jev-test',
    decisions: { skill: { choices: ['testing'], evaluations: {} },
      ...(skip ? {} : { subagent: { choice: answer ?? subagent[0].id, confidence: 0.9 } }) } };
  const code = 'import json,os,sys,route,claude_route\n'
    + 'stub=json.loads(os.environ["JEV_TEST_ROUTE"])\n'
    + 'def fake(data):\n    if "error" in stub: raise route.RoutingError(stub["error"])\n    return stub\n'
    + 'route.route=fake\nsys.exit(claude_route.main(["begin"]))';
  const input = { session_id: h.session, original, request: { host: 'Claude Code',
    task: 'Review a bounded module', decisions }, ...(skip ? { skip_subagent: skip } : {}) };
  const run = python(['-c', code], JSON.stringify(input), h.state, { JEV_TEST_ROUTE: JSON.stringify(stub) });
  assert.equal(run.exitCode, 0, run.stdout + run.stderr);
  return JSON.parse(run.stdout);
}

function briefed(id, receipt, extra = {}) {
  return child(id, { prompt: `Review the module.\n${receipt.brief_line}\nReport findings.`,
    ...(receipt.model === null ? {} : { model: receipt.model }), ...extra });
}

// A combined spawn as the agent issues it: Agent.model and Agent.effort from the receipt.
async function combined(h, e, effort, inner) {
  return agentCall(h, e, effort === null || effort === undefined ? {} : { effort }, inner);
}

function child(id = 'spawn-1', extra = {}) {
  return { tool_use_id: id, prompt: 'Review a concurrent change', description: 'Inspect',
    parentModel: 'sonnet', subagentType: 'Explore', fork: false, ...extra };
}

async function spawn(h, e = child(), actual = 'claude-haiku-test') {
  let input, count = 0;
  const output = { model: actual, agentId: 'child-id' };
  const result = await h.event('agent.spawn', e, async value => { input = value; count++; return output; });
  assert.equal(result, output); assert.equal(count, 1);
  return input;
}

// Runs the parent's Agent tool call around its spawn, as the host does.
async function agentCall(h, e, args, inner = () => spawn(h, e)) {
  return h.event('tool.call', { tool: 'Agent', tool_use_id: e.tool_use_id, agentId: e.parentAgentId,
    description: e.description, prompt: e.prompt, ...args }, inner);
}

// Drives one turn.step generator; returns the request it sent down and the result.
async function step(h, e) {
  const sent = [];
  const body = h.event('turn.step', e, async function* (input) {
    sent.push(input); yield { kind: 'text', text: 'ok' };
    return { turnId: input.turnId, index: input.index, answer: 'ok', toolUses: [] };
  });
  const chunks = [];
  let item;
  while (!(item = await body.next()).done) chunks.push(item.value);
  assert.deepEqual(chunks, [{ kind: 'text', text: 'ok' }]);
  assert.equal(sent.length, 1);
  return { sent: sent[0], result: item.value };
}

function stepEvent(agentId, extra = {}) {
  return { turnId: 'turn', index: 0, model: 'claude-haiku-test', effort: 'high', messageCount: 1,
    ...(agentId === undefined ? {} : { agentId }), ...extra };
}

const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const models = candidates => [...new Set(candidates.map(item => item.model))];

const allOff = /skill=off subagent=off/;
const allOn = /skill=on subagent=on/;

test('the engine can list every environment variable the module reads', () => {
  const source = readFileSync(new URL('../claude/register.js', import.meta.url), 'utf8');
  const reads = [...source.matchAll(/\$\.env\.get\(([^)]*)\)/g)].map(match => match[1]);
  assert.ok(reads.length);
  for (const name of reads) assert.match(name, /^'[A-Z_]+'$/);
});

test('a human exclusion blocks later combined spawns', async () => {
  const h = host();
  await h.command('on all');
  const excluded = await h.command('exclude fable');
  assert.match(excluded.context[0], /Manually excluded models: fable/);
  assert.match(excluded.context[0], /Only explicit human exclude\/include commands change this list/);
  let dispatches = 0;
  const result = await h.event('agent.spawn', child('another-child', { model: 'fable' }),
    async e => { dispatches++; return { model: e.model, agentId: 'unexpected-start' }; });
  assert.equal(dispatches, 0, 'a manually excluded model must not start another child');
  assert.match(result.deny, /fable.*unavailable|unavailable.*fable/i);
  assert.equal(h.calls.processes.length, 0, 'manual exclusions must not add Jev requests');
});

test('native session registers controls with all decisions off and no API access', async () => {
  const h = host();
  await h.event('session.start', {});
  assert.equal(h.calls.commands[0].name, 'jev');
  assert.match(h.calls.commands[0].argumentHint, /skill subagent/);
  assert.ok(!h.calls.commands[0].argumentHint.includes('task'));
  assert.match((await h.command('status')).text, allOff);
  assert.equal(h.calls.env, 0); assert.equal(h.calls.processes.length, 0);
});

test('bare on and on all enable both supported decisions', async () => {
  for (const args of ['on', 'on all', 'on skill subagent']) {
    const h = host();
    assert.match((await h.command(args)).text, allOn);
    assert.equal(h.calls.processes.length, 0);
    await h.command('off skill');
    assert.match((await h.command('status')).text, /skill=off subagent=on/);
    await h.command('off subagent');
    assert.match((await h.command('')).text, allOff);
    await h.command('on');
    await h.command('off all');
    assert.match((await h.command('status')).text, allOff);
  }
});

test('task controls and invalid arguments leave flags unchanged', async () => {
  const h = host();
  await h.command('on skill');
  const envReads = h.calls.env;
  for (const args of ['on task', 'off task', 'on skill task', 'off task skill', 'status task', 'on all skill', 'enable']) {
    assert.match((await h.command(args)).text, /Usage/);
    assert.match((await h.command('status')).text, /skill=on subagent=off/);
  }
  assert.equal(h.calls.env, envReads);
  assert.equal(h.calls.processes.length, 0);
});

test('a missing key preserves enabled decisions and prints no key value', async () => {
  const h = host();
  await h.command('on skill'); h.key('');
  assert.match((await h.command('on subagent')).text, /JEV_API_KEY/);
  assert.match((await h.command('status')).text, /skill=on subagent=off/);
  assert.ok(!JSON.stringify(h.calls.logs).includes('synthetic-test-key'));
});

test('only explicit human-origin commands can enable or disable routing', async () => {
  const h = host();
  for (const origin of ['plugin', 'peer', 'scheduled-trigger', 'observer', 'unclassified']) {
    assert.match((await h.command('on all', origin)).text, /user command/);
    assert.match((await h.command('status')).text, allOff);
  }
  for (const origin of ['composer', 'bridge', 'sdk']) {
    assert.match((await h.command('on', origin, 'shuaigle:jev')).text, allOn);
    assert.match((await h.command('off', 'plugin')).text, /user command/);
    assert.match((await h.command('status')).text, allOn);
    await h.command('off');
  }
  assert.equal(h.calls.env, 3);
});

test('installed new and old Jev skills reuse the command without conflicting registration', async () => {
  for (const entry of [
    { name: 'jev', source: 'user', description: 'Jev routing for optional skills and subagent model/effort pairs.' },
    { name: 'jev', source: 'user', description: 'Jev routing for optional skills and subagent models.' },
    { name: 'jev', source: 'user', description: 'Jev routing for task models, skills, and subagent models.' },
    { name: 'jev', source: 'plugin', plugin: 'shuaigle', description: 'Jev' },
  ]) {
    const h = host({ commands: [entry] });
    assert.match((await h.command('on subagent')).text, /subagent=on/);
    assert.equal(h.calls.commands.length, 0);
    assert.match((await h.command('on task')).text, /Usage/);
  }
});

test('an unrelated bare command is preserved while namespaced controls remain available', async () => {
  const h = host({ commands: [{ name: 'jev', source: 'user', description: 'Manage journal entries' }] });
  await h.event('session.start', {});
  const e = { command: 'jev', args: 'on all', origin: { kind: 'composer' } };
  const output = { text: 'Existing output' }; let count = 0;
  assert.equal(await h.event('command.run', e, async input => { count++; assert.equal(input, e); return output; }), output);
  assert.equal(count, 1); assert.equal(h.calls.env, 0); assert.equal(h.calls.commands.length, 0);
  assert.ok(h.calls.logs.some(text => text.includes('/shuaigle:jev')));
  assert.match((await h.command('status', 'composer', 'shuaigle:jev')).text, allOff);
  assert.match((await h.command('on', 'composer', 'shuaigle:jev')).text, allOn);
});

test('all-off and skill-only native behavior make no model requests', async () => {
  const h = host();
  await h.event('session.start', {});
  const e = child(); assert.equal(await spawn(h, e, 'sonnet'), e);
  await h.command('on skill');
  assert.equal(await spawn(h, child('skill-only'), 'sonnet').then(value => value.model), undefined);
  const submitted = { text: 'Read and summarize', context: ['existing'] };
  const prompt = await h.event('prompt.submit', submitted);
  assert.equal(prompt.text, submitted.text); assert.equal(prompt.context[0], 'existing');
  assert.match(prompt.context[1], /skill=on subagent=off/);
  assert.match(prompt.context[1], /zero or more optional skills once per independent work unit/);
  const rules = (await h.command('status')).context[0];
  assert.match(rules, /zero or more optional skills once per/);
  assert.match(rules, /including failures.*continuations/);
  assert.match(rules, /mandatory skill rules/);
  assert.equal(h.calls.processes.length, 0);
});

test('prompts carry the full rules once and again after a main compaction, otherwise the compact state', async () => {
  const store = new Map();
  await host({ store }).command('on all');
  const h = host({ store });
  await h.event('session.start', {});
  const submit = async () => (await h.event('prompt.submit', { text: 'Continue' })).context[0];
  const full = await submit();
  assert.match(full, allOn);
  assert.match(full, /one combined Jev batch per child unit/);
  assert.match(full, /Explicit user choices and mandatory skill rules still apply/);
  const compact = await submit();
  assert.match(compact, allOn);
  assert.match(compact, /Manually excluded models: none\./);
  assert.ok(compact.includes(`python3 '${HELPER}' begin`));
  assert.ok(compact.includes('"session_id":"session-a"'));
  assert.match(compact, /brief_line, model and effort into the Agent call/);
  assert.match(compact, /denies a spawn without a matching receipt/);
  assert.match(compact, /Full rules: the last full JEV_NATIVE_ROUTING context\./);
  assert.ok(compact.length < 500, `compact context is ${compact.length} characters`);
  assert.equal(await submit(), compact);
  const compacted = { messages: [] };
  for (const [trigger, extra, answer] of [
    ['precompute', {}, compacted],
    ['auto', {}, { skip: 'nothing to compact' }],
    ['auto', { agentId: 'child-id' }, compacted],
  ]) {
    const e = { trigger, messages: [], ...extra };
    assert.equal(await h.event('session.compact', e, async () => answer), answer);
    assert.equal(await submit(), compact, `${trigger} ${JSON.stringify(extra)} keeps the main rules`);
  }
  for (const trigger of ['manual', 'auto', 'plugin']) {
    assert.equal(await h.event('session.compact', { trigger, messages: [] }, async () => compacted), compacted);
    assert.equal(await submit(), full, `${trigger} compaction sends the full rules again`);
    assert.equal(await submit(), compact);
  }
  assert.equal(h.calls.processes.length, 0); assert.equal(h.calls.claims.length, 0);
});

test('every /jev command carries the full rules and all-off prompts never do', async () => {
  const h = host();
  await h.event('session.start', {});
  const submit = async () => (await h.event('prompt.submit', { text: 'Continue' })).context[0];
  const off = await submit();
  assert.match(off, allOff);
  assert.match(off, /only explicit \/jev commands change the flags/);
  assert.ok(off.length < 200, `all-off context is ${off.length} characters`);
  for (const args of ['on all', 'status', 'exclude fable', 'include fable', 'on task']) {
    const result = await h.command(args);
    assert.match(result.context[0], /Explicit user choices and mandatory skill rules still apply/, args);
    assert.ok(!(await submit()).includes('Explicit user choices'), `the prompt after ${args} stays compact`);
  }
  await h.command('exclude fable');
  assert.match(await submit(), /Manually excluded models: fable\./);
  await h.command('off skill');
  const native = await submit();
  assert.match(native, /skill=off subagent=on/);
  assert.match(native, /leave Agent.model and Agent.effort unset unless the user fixed them/);
  assert.ok(!native.includes(HELPER));
  await h.command('off');
  assert.equal(await submit(), off.replace('none', 'fable'));
});

test('combined routing applies a matching receipt without a native request', async () => {
  const h = host(); await h.command('on');
  const receipt = prepare(h);
  assert.deepEqual([receipt.status, receipt.model, receipt.effort, receipt.skills], ['recommended', 'haiku', 'low', ['testing']]);
  const e = briefed('prepared', receipt);
  assert.equal(await combined(h, e, 'low'), e);
  assert.equal(await spawn(h, { ...e }).then(value => value.model), 'haiku');
  let count = 0;
  assert.match((await h.event('agent.spawn', { ...e, model: 'opus' }, async () => { count++; })).deny,
    /expected model=haiku/);
  assert.equal(count, 0);
  assert.equal(h.calls.claims.length, 1, 'repeated events of one spawn reuse its claim');
  const claim = JSON.parse(h.calls.claims[0].init.stdin);
  assert.deepEqual(h.calls.claims[0].argv, ['python3', HELPER, 'claim']);
  assert.deepEqual(claim, { session_id: 'session-a', receipt_id: receipt.receipt_id,
    spawn: JSON.stringify([null, 'prepared']), model: 'haiku', effort: 'low', brief_line: receipt.brief_line });
  assert.equal(h.calls.processes.length, 0); assert.equal(h.calls.configs, 0);
  const status = await h.command('status');
  assert.match(status.text,
    new RegExp(`last subagent receipt=${receipt.receipt_id} requested=haiku actual=claude-haiku-test effort requested=low skills=testing`));
  const rules = status.context[0];
  assert.match(rules, /one combined Jev batch per child unit/);
  assert.match(rules, /native hook never reroutes this combined path/);
  assert.match(rules, /report effort-routing unavailable/);
  assert.match(rules, /keep model and skill decisions in that same batch/);
  assert.match(rules, /effort:null means omit Agent.effort and use host-controlled effort/);
  assert.match(rules, /concrete effort is this skill's explicit per-invocation instruction/);
  assert.ok(rules.includes(`python3 '${HELPER}' begin`));
  assert.ok(rules.includes('"session_id":"session-a"'));
  assert.match(rules, /brief_line verbatim/);
  assert.match(rules, /denies/);
  const prompt = await h.event('prompt.submit', { text: 'Continue the child work' });
  assert.ok(prompt.context[0].includes(`python3 '${HELPER}' begin`));
  assert.ok(prompt.context[0].includes('"session_id":"session-a"'));
  assert.match(prompt.context[0], /brief_line, model and effort/);
  assert.match(prompt.context[0], /denies a spawn without a matching receipt/);
  await h.command('off skill');
  assert.equal((await spawn(h, child('native-after-off'))).model, 'haiku');
  assert.equal(h.calls.processes.length, 1, 'subagent-only mode keeps native routing');
  assert.equal(h.calls.claims.length, 1);
  assert.ok(!(await h.event('prompt.submit', { text: 'x' })).context[0].includes(HELPER));
});

test('combined routing denies a spawn without a routing receipt and names the helper', async () => {
  const h = host(); await h.command('on all');
  const receipt = prepare(h);
  const unknown = receipt.brief_line.replace(receipt.receipt_id, 'r-0000000000000000');
  let count = 0;
  for (const [e, reason] of [
    [child('no-line', { model: 'sonnet' }), /no "Jev routing: " line/],
    [child('unset'), /no "Jev routing: " line/],
    [child('twice', { model: 'haiku', prompt: `${receipt.brief_line}\n${receipt.brief_line}` }), /2 "Jev routing: " lines/],
    [child('garbled', { model: 'haiku', prompt: 'Jev routing: {receipt' }), /unreadable/],
    [child('unknown', { model: 'haiku', prompt: unknown }), /no routing receipt r-0000000000000000/],
  ]) {
    const result = await combined(h, e, 'low', () => h.event('agent.spawn', e, async () => { count++; }));
    assert.match(result.deny, reason);
    assert.ok(result.deny.includes(`python3 '${HELPER}' begin`));
    // A delegating child sees no prompt context, so the denial carries the receipt rules.
    assert.ok(result.deny.includes('"session_id":"session-a"'));
    assert.match(result.deny, /each receipt serves one spawn for 30 minutes/);
    assert.equal(result.deny, result.deny.trimEnd());
  }
  assert.equal(count, 0); assert.equal(h.calls.processes.length, 0);
  assert.equal(await combined(h, briefed('valid', receipt), 'low').then(value => value.model), 'haiku');
});

test('a spawn whose model, effort or brief differs from its receipt is denied without consuming it', async () => {
  const h = host(); await h.command('on');
  const receipt = prepare(h);
  let count = 0;
  for (const [e, effort, reason] of [
    [briefed('model', receipt, { model: 'sonnet' }), 'low', /model=haiku effort=low/],
    [briefed('model-unset', receipt, { model: undefined }), 'low', /model=haiku effort=low/],
    [briefed('effort', receipt), 'high', /model=haiku effort=low/],
    [briefed('effort-unset', receipt), null, /model=haiku effort=low/],
    [briefed('brief', receipt, { prompt: receipt.brief_line.replace('testing', 'docs') }), 'low', /brief line/],
  ]) {
    const result = await combined(h, e, effort, () => h.event('agent.spawn', e, async () => { count++; }));
    assert.match(result.deny, reason);
    assert.ok(result.deny.includes(receipt.brief_line));
  }
  assert.equal(count, 0);
  assert.equal((await combined(h, briefed('matching', receipt), 'low')).model, 'haiku');
});

test('a failed routing receipt permits only the original spawn settings', async () => {
  const h = host(); await h.command('on');
  const failed = prepare(h, { error: 'network_error', original: { model: 'sonnet', effort: 'medium' } });
  assert.deepEqual([failed.status, failed.code, failed.model, failed.effort, failed.skills],
    ['fallback', 'network_error', 'sonnet', 'medium', []]);
  const e = briefed('fallback', failed);
  assert.equal(await combined(h, e, 'medium'), e);
  assert.ok(h.calls.logs.some(text => text.includes(`routing failed (network_error); receipt ${failed.receipt_id} keeps the original spawn settings`)));
  assert.match((await h.command('status')).text, /routing=fallback\(network_error\)/);
  const unset = prepare(h, { error: 'missing_api_key' });
  assert.equal((await combined(h, briefed('fallback-unset', unset), null)).model, undefined);
  const other = prepare(h, { error: 'http_error', original: { model: 'sonnet', effort: null } });
  const swapped = briefed('swapped', other, { model: 'opus' });
  assert.match((await combined(h, swapped, null, () => h.event('agent.spawn', swapped, async () => {}))).deny,
    /model=sonnet effort=null/);
  const fixed = prepare(h, { skip: 'fixed_effort_unverified', original: { model: 'opus', effort: 'max' } });
  assert.deepEqual([fixed.status, fixed.model, fixed.effort, fixed.skills], ['recommended', 'opus', 'max', ['testing']]);
  assert.equal((await combined(h, briefed('fixed', fixed), 'max')).model, 'opus');
  assert.equal(h.calls.processes.length, 0);
});

test('a receipt serves one spawn in its own session only', async () => {
  const a = host(); await a.command('on');
  const receipt = prepare(a);
  await combined(a, briefed('first', receipt), 'low');
  const second = briefed('second', receipt);
  let count = 0;
  assert.match((await combined(a, second, 'low', () => a.event('agent.spawn', second, async () => { count++; }))).deny,
    /already used by another spawn/);
  const unkeyed = briefed(undefined, receipt, { tool_use_id: undefined });
  assert.match((await a.event('agent.spawn', unkeyed, async () => { count++; })).deny, /already used/);
  const b = host({ session: 'session-b', state: a.state }); await b.command('on');
  const foreign = prepare(a);
  const e = briefed('foreign', foreign);
  assert.match((await combined(b, e, 'low', () => b.event('agent.spawn', e, async () => { count++; }))).deny,
    /no routing receipt/);
  assert.equal(count, 0);
  assert.equal((await combined(a, briefed('own-session', foreign), 'low')).model, 'haiku');
  const restarted = host({ state: a.state }); await restarted.command('on');
  const reused = briefed('after-reload', receipt);
  assert.match((await combined(restarted, reused, 'low', () => restarted.event('agent.spawn', reused, async () => { count++; }))).deny,
    /already used/, 'a module reload does not revive a consumed receipt');
  assert.equal(count, 0);
});

test('fork, resume and workflow spawns pass through combined routing without a receipt', async () => {
  const h = host(); await h.command('on');
  for (const e of [child('fork', { fork: true }), child('resume', { resume: { agentId: 'x' } }),
    child('workflow', { workflow: { runId: 'wf', agentIndex: 0 } })]) {
    assert.equal(await spawn(h, e, 'sonnet'), e);
  }
  assert.equal(h.calls.claims.length, 0); assert.equal(h.calls.processes.length, 0);
});

test('an unavailable receipt helper blocks combined spawns and says how to proceed', async () => {
  for (const claim of [async () => ({ exitCode: 1, stdout: 'Traceback', stderr: 'boom' }),
    async () => { throw new Error('python3 missing'); }]) {
    const h = host({ claim }); await h.command('on');
    const e = child('helper-down', { model: 'haiku', prompt: prepare(host(), {}).brief_line });
    let count = 0;
    const result = await combined(h, e, 'low', () => h.event('agent.spawn', e, async () => { count++; }));
    assert.match(result.deny, /receipt check failed/);
    assert.match(result.deny, /\/jev off skill/);
    assert.equal(count, 0);
    assert.ok(!result.deny.includes('Traceback'));
  }
});

test('main-turn events keep the model, effort and dispatch unchanged', async () => {
  const h = host({ effort: 'low' }); await h.command('on subagent');
  for (const name of ['turn.start', 'turn.complete']) {
    assert.equal(h.hooks.has(name), false);
    const e = { turnId: 'main', text: 'Use another model', model: 'opus', effort: 'max' };
    const got = await h.event(name, e);
    assert.equal(got, e); assert.equal(got.model, 'opus'); assert.equal(got.effort, 'max');
  }
  await spawn(h);
  const main = stepEvent(undefined, { model: 'opus', effort: 'max' });
  const { sent, result } = await step(h, main);
  assert.equal(sent, main); assert.equal(result.answer, 'ok');
  const unknown = stepEvent('another-child');
  assert.equal((await step(h, unknown)).sent, unknown);
  assert.equal(h.calls.processes.length, 1); assert.equal(h.calls.sleeps.length, 0);
});

test('turn.step applies the selected effort to every model request of the routed child', async () => {
  const h = host({ effort: 'xhigh' }); await h.command('on subagent');
  await spawn(h);
  for (const index of [0, 1, 2]) {
    const e = stepEvent('child-id', { index });
    const { sent, result } = await step(h, e);
    assert.deepEqual(sent, { ...e, effort: 'xhigh' }); assert.equal(result.index, index);
  }
  assert.equal(h.calls.logs.filter(text => text.includes('effort requested=xhigh actual=unverified')).length, 1);
  assert.match((await h.command('status')).text,
    /effort requested=xhigh actual=unverified \(the host lowers an unsupported effort without reporting it\)/);
  assert.ok(!(await h.command('status')).text.includes('applied'));
});

test('a child model without effort is sent none and reports that actual effort', async () => {
  const h = host({ effort: 'low' }); await h.command('on subagent'); await spawn(h);
  const e = stepEvent('child-id', { effort: undefined }); delete e.effort;
  assert.equal((await step(h, e)).sent, e);
  assert.match((await h.command('status')).text, /effort requested=low actual=none \(the model takes no effort\)/);
});

test('CLAUDE_CODE_EFFORT_LEVEL locks effort: model-only candidates and no step rewrite', async () => {
  const h = host({ effortEnv: 'medium' }); await h.command('on subagent');
  assert.equal((await spawn(h)).model, 'haiku');
  const candidates = JSON.parse(h.calls.processes[0].init.stdin).decisions.subagent;
  assert.deepEqual(candidates.map(item => item.effort), [null, null, null]);
  const e = stepEvent('child-id', { effort: 'medium' });
  assert.equal((await step(h, e)).sent, e);
  assert.ok(h.calls.logs.some(text => text.includes('effort locked by CLAUDE_CODE_EFFORT_LEVEL')));
  assert.match((await h.command('status')).text, /effort locked by CLAUDE_CODE_EFFORT_LEVEL/);
});

test('a child step that arrives before its spawn answers waits for the effort mapping', async () => {
  const h = host({ effort: 'max' }); await h.command('on subagent');
  let answer;
  const dispatched = h.event('agent.spawn', child(), async () => new Promise(done => { answer = done; }));
  while (!answer) await new Promise(done => setImmediate(done));
  const early = step(h, stepEvent('child-id'));
  await new Promise(done => setImmediate(done));
  assert.deepEqual(h.calls.sleeps, [3000]);
  answer({ model: 'claude-haiku-test', agentId: 'child-id' });
  assert.equal((await early).sent.effort, 'max');
  await dispatched;
  const timedOut = host({ effort: 'max', sleep: async () => {} }); await timedOut.command('on subagent');
  timedOut.event('agent.spawn', child(), async () => new Promise(() => {}));
  await new Promise(done => setImmediate(done));
  const e = stepEvent('slow-child');
  assert.equal((await step(timedOut, e)).sent, e);
});

test('a resumed child keeps its agentId and its selected effort', async () => {
  const h = host({ effort: 'low' }); await h.command('on subagent'); await spawn(h);
  const resume = child('resume-call', { resume: { agentId: 'child-id' } });
  let resumed;
  await h.event('agent.spawn', resume, async input => { resumed = input; return { model: 'claude-haiku-test', agentId: 'child-id' }; });
  assert.equal(resumed, resume);
  assert.equal((await step(h, stepEvent('child-id', { index: 5 }))).sent.effort, 'low');
  assert.equal(h.calls.processes.length, 1);
});

test('a spawn without a stable ID routes the model only', async () => {
  const h = host(); await h.command('on subagent');
  await spawn(h, child(undefined, { tool_use_id: undefined }));
  const candidates = JSON.parse(h.calls.processes[0].init.stdin).decisions.subagent;
  assert.ok(candidates.every(item => item.effort === null));
  assert.equal((await step(h, stepEvent('child-id'))).sent.effort, 'high');
});

test('one stable spawn routes once and reuses its choice through repeated dispatches', async () => {
  const h = host(); await h.command('on subagent');
  const e = child();
  assert.equal((await spawn(h, e)).model, 'haiku');
  assert.equal((await spawn(h, { ...e })).model, 'haiku');
  assert.equal(h.calls.processes.length, 1); assert.equal(h.calls.configs, 1);
  assert.equal(h.calls.logs.filter(text => text.includes('actual=claude-haiku-test')).length, 1);
  const call = h.calls.processes[0];
  assert.deepEqual(call.argv, ['python3', '/test/plugin/skills/jev/scripts/route.py']);
  assert.equal(call.init.timeoutMs, 17000); assert.equal(call.init.env, undefined);
  const request = JSON.parse(call.init.stdin);
  assert.deepEqual(Object.keys(request.decisions), ['subagent']);
  assert.equal(request.current_model, undefined); assert.equal(request.models, undefined);
  assert.ok(!call.init.stdin.includes(e.prompt));
});

test('native candidates are atomic model/effort options with opaque IDs', async () => {
  const h = host({ effort: 'medium' }); await h.command('on subagent');
  const applied = await spawn(h);
  assert.equal(applied.model, 'haiku'); assert.equal(Object.hasOwn(applied, 'effort'), false);
  const candidates = JSON.parse(h.calls.processes[0].init.stdin).decisions.subagent;
  assert.deepEqual(candidates.map(item => [item.model, item.effort]),
    ['sonnet', 'opus', 'haiku'].flatMap(model => EFFORTS.map(effort => [model, effort])));
  for (const item of candidates) {
    assert.deepEqual(Object.keys(item).sort(), ['description', 'effort', 'id', 'model']);
    assert.notEqual(item.id, item.model); assert.match(item.description, /lowers or drops/);
  }
  assert.ok(h.calls.logs.some(text => text.includes('effort requested=medium actual=awaiting first request')));
  const status = await h.command('status');
  assert.match(status.text, /effort requested=medium actual=awaiting first request/);
  assert.ok(!status.context[0].includes('no verified per-spawn effort control'));
  assert.match(status.context[0], /Native candidates pair each offered model with low, medium, high, xhigh and max/);
  assert.match(status.context[0], /CLAUDE_CODE_EFFORT_LEVEL/);
});

test('native candidates use every effort level per model regardless of the session effort row', () => {
  const candidates = modelCandidates([
    { key: 'model', kind: 'choice', isLocked: false, value: 'sonnet', options: ['sonnet', 'haiku'] },
    { key: 'effort', kind: 'choice', isLocked: false, value: 'max', options: ['low', 'max'] },
  ]);
  assert.deepEqual(candidates.map(item => [item.model, item.effort]),
    ['sonnet', 'haiku'].flatMap(model => EFFORTS.map(effort => [model, effort])));
  assert.deepEqual(modelCandidates([{ key: 'model', kind: 'choice', isLocked: false, options: ['haiku'] }],
    undefined, new Set(), [null]).map(item => item.effort), [null]);
});

test('a recommendation cannot substitute a model or effort outside the chosen atomic option', async () => {
  for (const subagent of [
    { choice: 'subagent-2', model: 'opus', effort: null, confidence: 0.9 },
    { choice: 'subagent-2', model: 'haiku', effort: 'low', confidence: 0.9 },
    { choice: 'haiku', model: 'haiku', effort: null, confidence: 0.9 },
    { choice: 'subagent-10', model: 'haiku', effort: 'max', confidence: 0.9 },
    { choice: 'subagent-10', model: 'haiku', effort: null, confidence: 0.9 },
  ]) {
    const h = host({ process: async () => ({ exitCode: 0, stderr: '', stdout: JSON.stringify({
      status: 'recommended', decisions: { subagent } }) }) });
    await h.command('on subagent'); const e = child();
    assert.equal(await spawn(h, e, 'sonnet'), e);
    assert.equal(await spawn(h, e, 'sonnet'), e);
    assert.equal(h.calls.processes.length, 1);
  }
});

test('explicit effort remains unchanged without guessing a compatible model', async () => {
  const h = host(); await h.command('on subagent');
  const e = child('explicit-effort');
  assert.equal(await agentCall(h, e, { effort: 'low' }, () => spawn(h, e, 'sonnet')), e);
  assert.equal(h.calls.processes.length, 0);
  const own = stepEvent('child-id', { effort: 'low' });
  assert.equal((await step(h, own)).sent, own);
  assert.ok(h.calls.logs.some(text => text.includes('explicit effort has no verified compatible model inventory')));
  const rules = (await h.command('status')).context[0];
  assert.match(rules, /user fixed effort and compatible models cannot be verified/);
  assert.match(rules, /preserve the original model and that effort, route only optional skills/);
  assert.match(rules, /never replace the user's value with null/);
  const continuation = child('explicit-effort');
  assert.equal(await spawn(h, continuation, 'sonnet'), continuation);
  assert.equal(h.calls.processes.length, 0);
  await h.command('on skill');
  const receipt = prepare(h, { skip: 'fixed_effort_unverified', original: { model: 'haiku', effort: 'medium' } });
  const prepared = briefed('prepared-pair', receipt);
  assert.equal(await agentCall(h, prepared, { model: 'haiku', effort: 'medium' }), prepared);
  assert.equal(h.calls.processes.length, 0);
});

test('only the Agent tool call reveals explicit effort; the spawn input has no effort field', async () => {
  const h = host({ effort: 'max' }); await h.command('on subagent');
  const other = { tool: 'Read', tool_use_id: 'spawn-1', file_path: 'note.txt', effort: 'low' };
  assert.equal(await h.event('tool.call', other), other);
  assert.equal((await spawn(h)).model, 'haiku');
  assert.equal(h.calls.processes.length, 1);
  assert.equal((await step(h, stepEvent('child-id'))).sent.effort, 'max');
  const nested = child('nested', { parentAgentId: 'child-id' });
  assert.equal(await agentCall(h, nested, { effort: 'low' }, () => spawn(h, nested, 'sonnet')), nested);
  assert.equal(h.calls.processes.length, 1);
});

test('combined default-effort receipts leave Agent.effort unset without a second routing call', async () => {
  const h = host(); await h.command('on');
  const receipt = prepare(h, { subagent: [{ id: 'model-only', model: 'haiku', effort: null,
    description: 'Haiku; effort capability unavailable' }] });
  assert.deepEqual([receipt.model, receipt.effort], ['haiku', null]);
  const prepared = briefed('combined-default', receipt);
  assert.equal(await combined(h, prepared, null), prepared);
  assert.equal(await spawn(h, { ...prepared }).then(value => value.model), 'haiku');
  const pinned = briefed('combined-pinned', prepare(h, { subagent: [{ id: 'model-only', model: 'haiku',
    effort: null, description: 'Haiku; effort capability unavailable' }] }));
  assert.ok((await combined(h, pinned, 'low', () => h.event('agent.spawn', pinned, async () => {}))).deny);
  assert.equal(h.calls.processes.length, 0);
  assert.equal(h.calls.configs, 0);
  assert.equal(Object.hasOwn(prepared, 'effort'), false);
  await h.command('off skill');
  assert.equal((await spawn(h, child('combined-default'))).model, 'haiku');
  assert.equal(h.calls.processes.length, 0);
});

test('concurrent dispatches of one spawn share the in-flight routing promise', async () => {
  let resolve;
  const pending = new Promise(done => { resolve = done; });
  const h = host({ process: async () => pending }); await h.command('on subagent');
  const a = spawn(h, child()), b = spawn(h, child());
  await new Promise(done => setImmediate(done));
  assert.equal(h.calls.processes.length, 1);
  resolve({ exitCode: 0, stdout: JSON.stringify({ status: 'recommended', decisions: {
    subagent: { choice: 'subagent-10', model: 'haiku', effort: 'low', confidence: 0.9 } } }), stderr: '' });
  assert.equal((await a).model, 'haiku'); assert.equal((await b).model, 'haiku');
});

test('separate spawn identities route separately even with identical prompts', async () => {
  const h = host(); await h.command('on subagent');
  await spawn(h, child('one')); await spawn(h, child('two'));
  await spawn(h, child('one', { parentAgentId: 'another-parent' }));
  assert.equal(h.calls.processes.length, 3);
});

test('continuing an existing child has no new spawn routing event', async () => {
  const h = host(); await h.command('on subagent'); await spawn(h);
  const followup = { tool: 'SendMessage', tool_use_id: 'followup',
    input: { to: 'child-id', message: 'Continue inspecting' } };
  assert.equal(await h.event('tool.call', followup), followup);
  assert.equal(h.calls.processes.length, 1);
});

test('native resume events keep the existing pair and never ask Jev again', async () => {
  const h = host(); await h.command('on subagent'); await spawn(h);
  const e = child('resume-event', { resume: { agentId: 'child-id' }, model: 'haiku', effort: 'low' });
  assert.equal(await spawn(h, e), e);
  assert.equal(h.calls.processes.length, 1); assert.equal(h.calls.configs, 1);
  assert.ok(h.calls.logs.some(text => text.includes('resumed agent keeps its existing model and effort')));
});

test('workflow agents with a shared tool ID use host dispatch without merging their independent work', async () => {
  const h = host(); await h.command('on subagent');
  for (const agentIndex of [1, 2]) {
    const e = child('shared-workflow-call', { workflow: { runId: 'wf_test', agentIndex } });
    assert.equal(await spawn(h, e, 'sonnet'), e);
  }
  assert.equal(h.calls.processes.length, 0); assert.equal(h.calls.configs, 0);
  assert.ok(h.calls.logs.some(text => text.includes('no safe independent unit/cache identification yet')));
  assert.ok(!h.calls.logs.some(text => text.includes('immutable')));
  assert.equal((await spawn(h, child('shared-workflow-call'))).model, 'haiku');
  assert.equal(h.calls.processes.length, 1);
});

test('failed routing is cached and keeps inheritance on repeated dispatch of the same spawn', async () => {
  const h = host({ process: async () => { throw new Error('private secret /private/path'); } });
  await h.command('on subagent'); const e = child();
  assert.equal(await spawn(h, e, 'sonnet'), e);
  assert.equal(await spawn(h, { ...e }, 'sonnet').then(value => value.model), undefined);
  assert.equal(h.calls.processes.length, 1);
  assert.equal(h.calls.logs.filter(text => text.includes('routing failed')).length, 1);
  assert.ok(!JSON.stringify(h.calls.logs).includes('private secret'));
  assert.ok(!JSON.stringify(h.calls.logs).includes('/private/path'));
});

test('missing-key fallback is remembered even if the key becomes available later', async () => {
  const h = host(); await h.command('on subagent'); h.key('');
  await spawn(h, child(), 'sonnet'); h.key('new-synthetic-key');
  await spawn(h, child(), 'sonnet'); assert.equal(h.calls.processes.length, 0);
  await spawn(h, child('new-child')); assert.equal(h.calls.processes.length, 1);
});

test('invalid recommendations fail once without leaking output or dispatching another spawn', async () => {
  for (const process of [
    async () => ({ exitCode: 1, stdout: 'secret-output', stderr: 'private-error' }),
    async () => ({ exitCode: 0, stdout: 'invalid JSON', stderr: '' }),
    async () => ({ exitCode: 0, stdout: JSON.stringify({ status: 'recommended', decisions: {
      subagent: { choice: 'private/model', confidence: 1 } } }), stderr: '' }),
  ]) {
    const h = host({ process }); await h.command('on subagent');
    await spawn(h, child(), 'sonnet'); await spawn(h, child(), 'sonnet');
    assert.equal(h.calls.processes.length, 1);
    assert.ok(!JSON.stringify(h.calls.logs).includes('secret-output'));
    assert.ok(!JSON.stringify(h.calls.logs).includes('private-error'));
  }
});

test('downstream spawn errors propagate once and retain the already consumed route', async () => {
  const h = host(); await h.command('on subagent'); let count = 0;
  const error = new Error('host rejected spawn');
  await assert.rejects(h.event('agent.spawn', child(), async () => { count++; throw error; }), error);
  assert.equal(count, 1); assert.equal(h.calls.processes.length, 1);
  assert.equal((await spawn(h)).model, 'haiku'); assert.equal(h.calls.processes.length, 1);
});

test('explicit child models and forks preserve host inputs without a Jev request', async () => {
  const h = host(); await h.command('on subagent');
  for (const e of [child('explicit', { model: 'opus' }), child('fork', { fork: true })]) {
    assert.equal(await spawn(h, e, 'opus'), e);
  }
  assert.equal(h.calls.processes.length, 0);
  assert.ok(h.calls.logs.some(text => text.includes('fork inherits')));
});

test('missing stable IDs report the limitation and route each event once without merging by prompt', async () => {
  const h = host(); await h.command('on subagent');
  const e = child(undefined, { tool_use_id: undefined });
  await spawn(h, e); await spawn(h, e);
  assert.equal(h.calls.processes.length, 2);
  assert.ok(h.calls.logs.some(text => text.includes('no stable spawn ID')));
});

test('disabling routing skips cached choices and reenabling does not retry consumed routing', async () => {
  const h = host(); await h.command('on subagent'); await spawn(h);
  await h.command('off'); const e = child();
  assert.equal(await spawn(h, e, 'sonnet'), e);
  await h.command('on subagent'); assert.equal((await spawn(h, e)).model, 'haiku');
  assert.equal(h.calls.processes.length, 1);
});

test('separate stores stay isolated and a session end clears cached routing but keeps saved flags', async () => {
  const a = host(), b = host(); await a.command('on subagent'); await spawn(a);
  assert.match((await b.command('status')).text, allOff);
  await a.event('session.end', {});
  assert.match((await a.command('status')).text, /skill=off subagent=on/);
  await spawn(a);
  assert.equal(a.calls.processes.length, 2);
});

test('after a /clear the new session id restores the saved routing and takes the full rules again', async () => {
  const store = new Map();
  const h = host({ store });
  await h.command('on all'); await h.command('exclude fable');
  await combined(h, briefed('before-clear', prepare(h)), 'low');
  const submit = async () => (await h.event('prompt.submit', { text: 'Continue' })).context[0];
  assert.ok(!(await submit()).includes('Explicit user choices'));
  // Another session saves meanwhile; the cleared conversation reads the store, not its old memory.
  await host({ store }).command('exclude opus');
  await h.event('session.end', { reason: 'clear', sessionId: 'session-a' });
  h.moveTo('session-b');
  const full = await submit();
  assert.match(full, allOn);
  assert.match(full, /Manually excluded models: fable, opus\./);
  assert.match(full, /Explicit user choices and mandatory skill rules still apply/);
  assert.ok(full.includes(`python3 '${HELPER}' begin`));
  assert.ok(full.includes('"session_id":"session-b"') && !full.includes('session-a'));
  const compact = await submit();
  assert.ok(!compact.includes('Explicit user choices') && compact.includes('"session_id":"session-b"'));
  assert.equal((await h.command('status')).text, 'Jev: skill=on subagent=on; unavailable=fable,opus',
    'the bare /jev still answers and the cleared conversation drops the last spawn evidence');
  assert.equal(h.calls.commands.length, 1, 'a /clear keeps the /jev registration');
  assert.equal((await combined(h, briefed('after-clear', prepare(h)), 'low')).model, 'haiku');
  await h.event('session.end', { reason: 'clear', sessionId: 'session-b' });
  h.moveTo('session-c');
  assert.equal((await h.command('off skill')).text, 'Jev: skill=off subagent=on; unavailable=fable,opus');
  assert.deepEqual(store.get('routing').enabled, ['subagent'], 'a command right after a /clear starts from the saved flags');
});

test('the last explicit command persists flags and exclusions into later sessions', async () => {
  const store = new Map();
  const first = host({ store }); await first.command('on all'); await first.command('exclude fable');
  const later = host({ store }); await later.event('session.start', {});
  assert.match((await later.command('status')).text, /skill=on subagent=on; unavailable=fable/);
  await later.command('off skill'); await later.command('include fable');
  assert.deepEqual(store.get('routing'), { enabled: ['subagent'], unavailable: [] });
  const reloaded = host({ store }); await reloaded.event('session.start', {});
  assert.match((await reloaded.command('status')).text, /skill=off subagent=on; unavailable=none/);
});

test('exclusions merge with what other sessions saved and flags follow the last command', async () => {
  const store = new Map();
  const a = host({ store }), b = host({ store });
  await a.event('session.start', {}); await b.event('session.start', {});
  await a.command('exclude fable'); await b.command('exclude opus');
  await a.command('on subagent'); await b.command('off');
  assert.deepEqual(store.get('routing'), { enabled: [], unavailable: ['fable', 'opus'] });
  assert.match((await a.command('status')).text, /subagent=on; unavailable=fable$/, 'a running session reads the store at start');
  const later = host({ store }); await later.event('session.start', {});
  assert.match((await later.command('status')).text, /skill=off subagent=off; unavailable=fable,opus/);
});

test('saved flags stay off without JEV_API_KEY while saved exclusions still apply', async () => {
  const store = new Map([['routing', { enabled: ['skill', 'subagent', 'task'], unavailable: ['fable', '/private/id'] }]]);
  const h = host({ store, key: '' }); await h.event('session.start', {});
  const text = (await h.command('status')).text;
  assert.match(text, /skill=off subagent=off; unavailable=fable; saved skill,subagent off until JEV_API_KEY is set/);
  assert.ok(h.calls.logs.some(line => line.includes('JEV_API_KEY is missing')));
  assert.deepEqual(store.get('routing').enabled, ['skill', 'subagent', 'task'], 'status and restore never rewrite the store');
});

test('an unavailable store keeps changes in this session and reports them unsaved', async () => {
  const h = host({ storeFails: true });
  assert.match((await h.command('on subagent')).text, /subagent=on; unavailable=none; not saved/);
  assert.match((await h.command('exclude fable')).text, /unavailable=fable; not saved/);
  assert.ok(h.calls.logs.some(line => line.includes('unreadable')));
  assert.ok(h.calls.logs.some(line => line.includes('could not be saved')));
});

test('live inventory filters virtual modes, context suffixes, duplicates and private IDs', () => {
  const candidates = modelCandidates([{ key: 'model', kind: 'choice', isLocked: false,
    options: ['default', 'sonnet', 'opus', 'haiku', 'fable', 'best', 'opusplan', 'sonnet[1m]',
      'claude-opus-test', 'arn:aws:private', '/private/model', 'custom/name', 'sonnet'] }]);
  assert.deepEqual(models(candidates), ['sonnet', 'opus', 'haiku', 'fable', 'claude-opus-test']);
  assert.deepEqual(modelCandidates([{ key: 'model', kind: 'choice', isLocked: true, options: ['sonnet'] }]), []);
  assert.deepEqual(modelCandidates([{ key: 'model', kind: 'text', options: ['sonnet'] }]), []);
});

test('locked, absent or restricted inventory falls back without API and is not retried for that spawn', async () => {
  for (const options of [{ rows: [] }, { settings: { availableModels: [] } },
    { rows: [{ key: 'model', kind: 'choice', isLocked: true, options: ['haiku'] }] }]) {
    const h = host(options); await h.command('on subagent');
    await spawn(h, child(), 'sonnet'); await spawn(h, child(), 'sonnet');
    assert.equal(h.calls.processes.length, 0); assert.equal(h.calls.configs, 1);
    assert.ok(h.calls.logs.some(text => /unavailable|locked/.test(text)));
  }
  const h = host({ settings: { availableModels: ['haiku'] } }); await h.command('on subagent'); await spawn(h);
  assert.deepEqual(models(JSON.parse(h.calls.processes[0].init.stdin).decisions.subagent), ['haiku']);
});

test('each independent spawn reads fresh candidates without rerouting earlier units', async () => {
  const h = host(); await h.command('on subagent'); await spawn(h, child('one'));
  h.rows([{ key: 'model', kind: 'choice', isLocked: false, options: ['haiku'] }]);
  await spawn(h, child('two')); await spawn(h, child('one'));
  assert.equal(h.calls.configs, 2);
  assert.deepEqual(models(JSON.parse(h.calls.processes[1].init.stdin).decisions.subagent), ['haiku']);
});

test('feature summaries contain no source text, code, secret values or private paths', () => {
  const source = 'Review a complex concurrent payment upload with images /private/project/file.js '
    + 'test-env-secret function privateAlgorithm() { return "secret"; }';
  const summary = summarizeTask(source);
  assert.match(summary, /review/); assert.match(summary, /concurrency/); assert.match(summary, /payments/);
  for (const value of ['test-env-secret', '/private/project', 'privateAlgorithm', 'file.js', source]) {
    assert.ok(!summary.includes(value));
  }
});

test('manual exclude/include is human-only, atomic, key-free and never enables routing', async () => {
  const h = host({ key: '' });
  assert.match((await h.command('exclude claude-fable-5-1')).text, /unavailable=fable/);
  assert.match((await h.command('status')).text, allOff);
  assert.equal(h.calls.env, 0); assert.equal(h.calls.processes.length, 0);
  for (const origin of ['plugin', 'peer', 'unclassified']) {
    assert.match((await h.command('include fable', origin)).text, /user command/);
    assert.match((await h.command('exclude opus', origin)).text, /user command/);
  }
  assert.match((await h.command('exclude opus /private/id')).text, /Usage/);
  assert.match((await h.command('status')).text, /unavailable=fable/);
  assert.match((await h.command('include Fable')).text, /unavailable=none/);
  assert.match((await h.command('include fable')).text, /does not verify restored quota/);
  assert.equal(h.calls.env, 0);
});

test('family exclusions filter aliases and full IDs while unknown quotas stay eligible', () => {
  const rows = [{ key: 'model', kind: 'choice', isLocked: false,
    options: ['fable', 'claude-fable-5-1', 'sonnet', 'claude-3-5-sonnet-20241022', 'haiku', 'opus'] }];
  assert.equal(models(modelCandidates(rows)).length, 6);
  assert.deepEqual(models(modelCandidates(rows, undefined, new Set(['claude-fable-5-1']))),
    ['sonnet', 'claude-3-5-sonnet-20241022', 'haiku', 'opus']);
  assert.deepEqual(models(modelCandidates(rows, undefined, ['sonnet', 'fable'])), ['haiku', 'opus']);
});

test('known exclusions guard fresh and cached native/combined choices without new routing or dispatch', async () => {
  const rows = [{ key: 'model', kind: 'choice', isLocked: false, options: ['fable', 'haiku'] }];
  const h = host({ rows, choice: 'fable' }); await h.command('on subagent');
  await spawn(h, child('cached-native'), 'claude-fable-5-1');
  await h.command('on skill');
  const receipt = prepare(h, { subagent: [{ id: 'fable', model: 'fable', effort: null, description: 'Fable' }] });
  await combined(h, briefed('cached-combined', receipt), null, () => spawn(h, briefed('cached-combined', receipt), 'claude-fable-5-1'));
  await h.command('exclude fable');
  let count = 0;
  for (const e of [child('cached-combined'), child('fresh', { model: 'claude-fable-5-1' })]) {
    const result = await h.event('agent.spawn', e, async () => { count++; });
    assert.match(result.deny, /fable.*unavailable/);
  }
  await h.command('off skill');
  const result = await h.event('agent.spawn', child('cached-native'), async () => { count++; });
  assert.match(result.deny, /fable.*unavailable/);
  assert.equal(count, 0); assert.equal(h.calls.processes.length, 1);
});

test('future native decisions omit manually excluded families and keep other model options', async () => {
  const h = host({ rows: [{ key: 'model', kind: 'choice', isLocked: false, options: ['fable', 'haiku'] }] });
  await h.command('on subagent'); await h.command('exclude fable');
  assert.equal((await spawn(h)).model, 'haiku');
  const request = JSON.parse(h.calls.processes[0].init.stdin);
  assert.deepEqual(models(request.decisions.subagent), ['haiku']);
  assert.deepEqual(request.decisions.subagent.map(item => item.effort), EFFORTS);
});

test('host quota failures pass through once without automatic exclusions or replay', async () => {
  for (const throws of [false, true]) {
    const h = host({ rows: [{ key: 'model', kind: 'choice', isLocked: false, options: ['fable', 'haiku'] }],
      choice: 'fable' });
    await h.command('on subagent'); let count = 0;
    const error = new Error('Fable is out of credits');
    const denial = { deny: error.message };
    const operation = h.event('agent.spawn', child('failed'), async e => {
      assert.equal(e.model, 'fable'); count++; if (throws) throw error; return denial;
    });
    if (throws) await assert.rejects(operation, value => value === error);
    else assert.equal(await operation, denial);
    assert.equal(count, 1); assert.equal(h.calls.processes.length, 1);
    assert.match((await h.command('status')).text, /unavailable=none/);
    assert.equal((await spawn(h, child('next-planned'), 'claude-fable-test')).model, 'fable');
    assert.equal(h.calls.processes.length, 2);
    assert.ok(JSON.parse(h.calls.processes[1].init.stdin).decisions.subagent.some(item => item.model === 'fable'));
  }
});

test('off pauses dispatch guards but retains manual exclusions across sessions', async () => {
  const h = host(); await h.command('on all'); await h.command('exclude fable'); await h.command('off');
  const e = child('off-allowed', { model: 'fable' }); assert.equal(await spawn(h, e, 'fable'), e);
  assert.match((await h.command('status')).text, /unavailable=fable/);
  await h.command('on skill');
  assert.equal(await spawn(h, e, 'fable'), e);
  await h.command('on subagent'); let count = 0;
  assert.ok((await h.event('agent.spawn', e, async () => { count++; })).deny);
  assert.equal(count, 0);
  const other = host(); assert.match((await other.command('status')).text, /unavailable=none/);
  await h.event('session.end', {}); assert.match((await h.command('status')).text, /unavailable=fable/);
});

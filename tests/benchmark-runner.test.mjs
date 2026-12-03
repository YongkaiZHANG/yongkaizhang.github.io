import test from 'node:test';
import assert from 'node:assert/strict';
import { createBenchmarkRunner } from '../experiments/benchmark-runner.mjs';

function fixture(config = {}) {
  const timers = new Map();
  const workers = [];
  const finishes = [];
  const results = [];
  let timerId = 0;
  const runner = createBenchmarkRunner({
    createWorker() {
      if (config.constructorError) throw new Error('module workers unavailable');
      const worker = {
        stops: 0,
        terminate() { this.stops++; },
        postMessage(input) {
          if (config.postError) throw new Error('could not clone');
          this.input = input;
        }
      };
      workers.push(worker);
      return worker;
    },
    onResult(input, result) {
      if (config.resultError) throw new Error('render error');
      results.push({ input, result });
    },
    onFinish(message) { finishes.push(message); },
    startTimer(action, delay) {
      assert.equal(delay, 20_000);
      timers.set(++timerId, action);
      return timerId;
    },
    stopTimer(id) { timers.delete(id); }
  });
  return { runner, timers, workers, finishes, results };
}

test('successful worker emits one result, terminates, and clears timeout', () => {
  const { runner, timers, workers, finishes, results } = fixture();
  runner.start({ side: 20 });
  runner.start({ side: 40 });
  assert.equal(workers.length, 1);
  assert.equal(runner.busy, true);
  workers[0].onmessage({ data: { result: { agrees: true } } });
  assert.deepEqual(results, [{ input: { side: 20 }, result: { agrees: true } }]);
  assert.deepEqual(finishes, [undefined]);
  assert.equal(workers[0].stops, 1);
  assert.equal(timers.size, 0);
  assert.equal(runner.busy, false);
});

test('cancel and timeout recover without letting stale events affect new runs', () => {
  const { runner, timers, workers, finishes, results } = fixture();
  runner.start({ side: 20 });
  const oldMessage = workers[0].onmessage;
  const oldTimeout = [...timers.values()][0];
  runner.cancel();
  runner.start({ side: 40 });
  oldMessage({ data: { result: { agrees: false } } });
  oldTimeout();
  assert.equal(runner.busy, true);
  assert.equal(workers[1].stops, 0);
  assert.deepEqual(results, []);
  [...timers.values()][0]();
  assert.match(finishes[0], /cancelled/i);
  assert.match(finishes[1], /timed out/i);
  assert.equal(timers.size, 0);
  assert.equal(runner.busy, false);
});

test('initialization, message decoding, malformed responses, and display failures clean up', () => {
  for (const [config, trigger, expected] of [
    [{ constructorError: true }, null, /could not start/],
    [{ postError: true }, null, /could not start/],
    [{}, worker => worker.onerror({ preventDefault() {} }), /failed to start or run/],
    [{}, worker => worker.onmessageerror(), /could not be read/],
    [{}, worker => worker.onmessage({ data: null }), /invalid response/],
    [{}, worker => worker.onmessage({ data: { error: 'invalid fixture' } }), /invalid fixture/],
    [{ resultError: true }, worker => worker.onmessage({ data: { result: {} } }), /render error/]
  ]) {
    const { runner, timers, workers, finishes } = fixture(config);
    runner.start({});
    trigger?.(workers[0]);
    assert.match(finishes[0], expected);
    assert.equal(runner.busy, false);
    assert.equal(timers.size, 0);
    if (workers[0]) assert.equal(workers[0].stops, 1);
  }
});

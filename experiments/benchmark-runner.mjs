/** Own one benchmark worker at a time. Every terminal path clears the same run. */
export function createBenchmarkRunner({ createWorker, onResult, onFinish, timeoutMs = 20_000,
  startTimer = setTimeout, stopTimer = clearTimeout }) {
  let active;

  function finish(run, error) {
    if (run !== active) return;
    active = undefined;
    if (run.timer !== undefined) stopTimer(run.timer);
    if (run.worker) {
      run.worker.onmessage = null;
      run.worker.onerror = null;
      run.worker.onmessageerror = null;
      run.worker.terminate();
    }
    onFinish(error);
  }

  return {
    get busy() { return Boolean(active); },

    start(inputs) {
      if (active) return;
      const run = {};
      active = run;
      try {
        const worker = createWorker();
        run.worker = worker;
        worker.onmessage = ({ data }) => {
          if (run !== active) return;
          if (!data || (!data.result && typeof data.error !== 'string')) {
            finish(run, 'The benchmark worker returned an invalid response.');
            return;
          }
          if (typeof data.error === 'string') {
            finish(run, data.error || 'The benchmark worker could not complete the run.');
            return;
          }
          try {
            onResult(inputs, data.result);
          } catch (error) {
            finish(run, error.message || 'The benchmark results could not be displayed.');
            return;
          }
          finish(run);
        };
        worker.onerror = event => {
          event.preventDefault?.();
          finish(run, 'The benchmark worker failed to start or run. You can try again.');
        };
        worker.onmessageerror = () => finish(run, 'The benchmark worker response could not be read. You can try again.');
        run.timer = startTimer(() => finish(run, 'The benchmark timed out. Try a smaller fixture or run it again.'), timeoutMs);
        worker.postMessage(inputs);
      } catch {
        finish(run, 'This browser could not start the benchmark worker.');
      }
    },

    cancel() {
      if (active) finish(active, 'Benchmark cancelled.');
    }
  };
}

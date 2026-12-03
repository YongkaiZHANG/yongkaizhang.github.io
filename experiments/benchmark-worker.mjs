import { benchmark } from './hybrid.mjs?v=2';

self.onmessage = ({ data }) => {
  try {
    self.postMessage({ result: benchmark(data) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};

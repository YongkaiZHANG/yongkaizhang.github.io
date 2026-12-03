import { benchmark } from './hybrid.mjs?v=d9a4a51607789297';

self.onmessage = ({ data }) => {
  try {
    self.postMessage({ result: benchmark(data) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};

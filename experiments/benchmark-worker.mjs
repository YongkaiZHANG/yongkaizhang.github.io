import { benchmark } from './hybrid.mjs?v=a965ad6cb14e05ad';

self.onmessage = ({ data }) => {
  try {
    self.postMessage({ result: benchmark(data) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};

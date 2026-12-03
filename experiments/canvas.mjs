/** Draw in logical coordinates with a backing store sized to the display. */
export function resizeCanvas(canvas, context, width, height) {
  const rect = canvas.getBoundingClientRect();
  const density = Math.min(window.devicePixelRatio || 1, 3);
  const bufferWidth = Math.max(1, Math.round(rect.width * density));
  const bufferHeight = Math.max(1, Math.round(rect.height * density));
  if (canvas.width !== bufferWidth) canvas.width = bufferWidth;
  if (canvas.height !== bufferHeight) canvas.height = bufferHeight;
  context.setTransform(bufferWidth / width, 0, 0, bufferHeight / height, 0, 0);
}

export function downloadJSON(filename, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ schemaVersion: 1, ...data }, null, 2) + '\n'], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

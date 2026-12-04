/** Let the browser save a blob as a file (used by the template download, real and mock). */
export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // give the browser a moment to start the download before freeing the blob
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

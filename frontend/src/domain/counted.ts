/** `1 ticket`, `5 tickets`. In a file of its own, so that the first load does not take a panel's words. */
export function counted(count: number, noun: string, plural = `${noun}s`): string {
  return `${count} ${count === 1 ? noun : plural}`;
}

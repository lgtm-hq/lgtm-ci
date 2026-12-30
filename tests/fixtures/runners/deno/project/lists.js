/** Two functions without a name: Deno calls both of them <anonymous>. */
export function doubled(all) {
  return all.map((value) => value * 2);
}

export function positive(all) {
  return all.filter((value) => value > 0);
}

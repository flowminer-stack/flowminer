/**
 * The first project, in list order, for which `has` resolves true, or the
 * first project when none does. Pages that show one project at a time use it
 * to open where there is something to see instead of an empty first project.
 * Checks run one at a time and stop at the first hit; a failed check counts
 * as "nothing here".
 */
export async function firstProjectWith<T extends { id: string }>(
  projects: T[],
  has: (projectId: string) => Promise<boolean>,
): Promise<string | undefined> {
  for (const p of projects) {
    try {
      if (await has(p.id)) return p.id;
    } catch {
      // try the next project
    }
  }
  return projects[0]?.id;
}

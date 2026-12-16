import { type ReactNode } from 'react';
import clsx from 'clsx';

const WIDTH = {
  /** Workspace pages: Overview, Projects, a project. */
  default: 'max-w-[1240px]',
  /** Log pages, which need room for a map and an inspector. */
  wide: 'max-w-[1320px]',
  /** One analysis on its own, a wizard step, project data. */
  narrow: 'max-w-[1140px]',
  full: 'max-w-none',
};

export interface PageProps {
  width?: keyof typeof WIDTH;
  /** Vertical gap between the page's blocks. 24px on workspace pages, 14px on log pages. */
  gap?: 'sm' | 'md' | 'lg';
  className?: string;
  children: ReactNode;
}

const GAP = { sm: 'gap-3.5', md: 'gap-5', lg: 'gap-6' };

/**
 * Centred column for a page's content. The shell's <main> already adds the
 * outer padding; this sets the max width and the rhythm between blocks.
 *
 *   <Page><PageHeader title="Overview" /> <section>...</section></Page>
 */
export function Page({ width = 'default', gap = 'lg', className, children }: PageProps) {
  return <div className={clsx('mx-auto flex w-full flex-col', WIDTH[width], GAP[gap], className)}>{children}</div>;
}

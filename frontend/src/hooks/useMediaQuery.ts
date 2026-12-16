import { useEffect, useState } from 'react';

/** True while the CSS media query matches. Updates when the window crosses it. */
export function useMediaQuery(query: string): boolean {
  const get = () =>
    typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia(query).matches;
  const [matches, setMatches] = useState(get);
  useEffect(() => {
    if (!window.matchMedia) return;
    const mq = window.matchMedia(query);
    const onChange = () => setMatches(mq.matches);
    onChange();
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [query]);
  return matches;
}

/** The Tailwind `xl` breakpoint, where the process view has room for every bar. */
export const XL_QUERY = '(min-width: 1280px)';

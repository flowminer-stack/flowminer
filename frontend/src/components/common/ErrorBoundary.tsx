import React, { Component, type ReactNode } from 'react';
import { useLocation } from 'react-router-dom';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui';
import { isChunkLoadError, reloadOnceForStaleChunk } from '@/utils/chunkReload';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
  /** When this value changes, a shown error clears and the children render again. */
  resetKey?: string;
}

interface State {
  hasError: boolean;
  error: Error | null;
  // True while a reload for a stale chunk is under way.
  reloading: boolean;
}

class ErrorBoundaryInner extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null, reloading: false };
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('ErrorBoundary caught:', error, info);
    // A chunk that 404s after an upgrade can't be fixed by rendering again,
    // because React.lazy keeps the failed import. Reload once to get the new
    // build. If a reload already ran, fall through to the error screen.
    if (isChunkLoadError(error) && reloadOnceForStaleChunk()) {
      this.setState({ reloading: true });
    }
  }

  componentDidUpdate(prev: Props) {
    if (this.state.hasError && prev.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, error: null, reloading: false });
    }
  }

  render() {
    if (this.state.hasError) {
      if (this.state.reloading) {
        return (
          <div className="flex min-h-[300px] items-center justify-center p-8" role="status">
            <p className="text-[13px] text-fg-muted">Loading the latest version...</p>
          </div>
        );
      }

      if (this.props.fallback) return this.props.fallback;

      const stale = isChunkLoadError(this.state.error);
      return (
        <div className="flex min-h-[300px] items-center justify-center p-8">
          <div className="text-center">
            <AlertCircle className="mx-auto mb-3 h-8 w-8 text-danger" />
            <h3 className="text-[14px] font-semibold text-fg">
              {stale ? 'FlowMiner was updated' : 'Something went wrong'}
            </h3>
            <p className="mt-1 max-w-md text-[12px] text-fg-muted">
              {stale
                ? 'This page is from an older version and can no longer load part of the app. Reload to get the new version.'
                : this.state.error?.message || 'An unexpected error occurred'}
            </p>
            <Button
              size="sm"
              className="mt-4"
              icon={<RefreshCw size={13} />}
              onClick={() =>
                stale
                  ? window.location.reload()
                  : this.setState({ hasError: false, error: null })
              }
            >
              {stale ? 'Reload page' : 'Try again'}
            </Button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

/**
 * Error boundary that clears itself when the user navigates, so an error on
 * one page doesn't follow them to the next. Must render inside the router.
 */
export default function ErrorBoundary(props: Omit<Props, 'resetKey'>) {
  const { pathname } = useLocation();
  return <ErrorBoundaryInner {...props} resetKey={pathname} />;
}

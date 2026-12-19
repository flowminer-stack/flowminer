import { type ReactNode } from 'react';
import { Dialog } from '@/components/ui';

interface ModalProps {
  isOpen: boolean;
  onClose: () => void;
  title?: string;
  children: ReactNode;
  footer?: ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl';
  /**
   * Don't close on a backdrop click, for forms where a stray click would throw
   * away the input. Escape and Close still work.
   */
  disableBackdropClose?: boolean;
}

/**
 * The older modal API, kept for its importers. It draws the ui Dialog, so
 * focus trap, Escape and focus restore come from there. Use Dialog in new code.
 */
export default function Modal({ isOpen, onClose, title, children, footer, size = 'md', disableBackdropClose }: ModalProps) {
  return (
    <Dialog
      open={isOpen}
      onClose={onClose}
      title={title}
      footer={footer}
      size={size}
      disableBackdropClose={disableBackdropClose}
      aria-label={title ? undefined : 'Dialog'}
    >
      {children}
    </Dialog>
  );
}

import { useState, type FormEvent } from 'react';
import { ShieldCheck, ShieldOff } from 'lucide-react';
import { auth as authApi, mfa as mfaApi } from '@/api/client';
import type { MfaEnrollment } from '@/types';
import { useAuthStore, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import CopyField from '@/components/common/CopyField';

const sixDigits = (v: string) => v.replace(/[^0-9]/g, '').slice(0, 6);

/** Settings > Security: turn two-step sign-in (TOTP) on and off. */
export default function MfaCard() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const addNotification = useUIStore((s) => s.addNotification);

  const [enrollment, setEnrollment] = useState<MfaEnrollment | null>(null);
  const [code, setCode] = useState('');
  const [disabling, setDisabling] = useState(false);
  const [usePassword, setUsePassword] = useState(false);
  const [proof, setProof] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const enabled = user?.mfa_enabled === true;

  const refreshUser = async () => setUser(await authApi.getMe());

  const start = async () => {
    setError(null);
    setBusy(true);
    try {
      setEnrollment(await mfaApi.enroll());
      setCode('');
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not start the setup. Try again.'));
    } finally {
      setBusy(false);
    }
  };

  const confirm = async (e: FormEvent) => {
    e.preventDefault();
    if (!enrollment) return;
    setError(null);
    setBusy(true);
    try {
      await mfaApi.verify(enrollment.secret, code);
      setEnrollment(null);
      setCode('');
      await refreshUser();
      addNotification({
        type: 'success',
        title: 'Two-step sign-in is on',
        message: 'From now on, sign-in asks for a code from your app.',
      });
    } catch (err) {
      setError(apiErrorMessage(err, "That code didn't work. Check the time on your phone and try the next code."));
    } finally {
      setBusy(false);
    }
  };

  const turnOff = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await mfaApi.disable(usePassword ? { password: proof } : { code: proof });
      setDisabling(false);
      setProof('');
      await refreshUser();
      addNotification({ type: 'success', title: 'Two-step sign-in is off' });
    } catch (err) {
      setError(apiErrorMessage(err, usePassword ? 'That password is wrong.' : "That code didn't work."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card mt-6 p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-[14px] font-semibold text-fg">
            Two-step sign-in
            <span className={enabled ? 'badge badge-emerald' : 'badge badge-slate'}>{enabled ? 'On' : 'Off'}</span>
          </h2>
          <p className="mt-1 max-w-lg text-[12px] text-fg-muted">
            Sign-in asks for a 6-digit code from an authenticator app (Google Authenticator,
            1Password, Authy and others) as well as your password.
          </p>
        </div>
        {!enabled && !enrollment && (
          <button onClick={start} disabled={busy} className="btn-primary shrink-0">
            <ShieldCheck size={15} />
            Set up
          </button>
        )}
        {enabled && !disabling && (
          <button onClick={() => { setDisabling(true); setError(null); }} className="btn-secondary shrink-0">
            <ShieldOff size={15} />
            Turn off
          </button>
        )}
      </div>

      {error && <p className="mt-4 text-[12px] text-danger" role="alert">{error}</p>}

      {enrollment && (
        <form onSubmit={confirm} className="mt-5 grid gap-5 border-t border-line pt-5 sm:grid-cols-[auto,1fr]">
          {enrollment.qr_svg ? (
            <img
              src={enrollment.qr_svg}
              alt="QR code for your authenticator app"
              className="h-40 w-40 rounded-lg border border-line bg-white p-1"
            />
          ) : null}
          <div className="space-y-4">
            <div>
              <p className="text-[12px] font-medium text-fg">1. Scan the code with your authenticator app</p>
              <p className="mt-1 text-[12px] text-fg-muted">Can't scan it? Enter this key in the app instead.</p>
              <div className="mt-2">
                <CopyField value={enrollment.secret} label="setup key" />
              </div>
            </div>
            <div>
              <label htmlFor="mfa-setup-code" className="text-[12px] font-medium text-fg">
                2. Enter the 6-digit code the app shows
              </label>
              <input
                id="mfa-setup-code"
                value={code}
                onChange={(e) => setCode(sixDigits(e.target.value))}
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                className="input mt-2 max-w-[10rem] font-mono tracking-widest"
              />
            </div>
            <div className="flex gap-2">
              <button type="submit" disabled={busy || code.length !== 6} className="btn-primary">
                Turn on
              </button>
              <button type="button" onClick={() => setEnrollment(null)} className="btn-ghost">
                Cancel
              </button>
            </div>
          </div>
        </form>
      )}

      {disabling && (
        <form onSubmit={turnOff} className="mt-5 space-y-3 border-t border-line pt-5">
          <label htmlFor="mfa-proof" className="block text-[12px] font-medium text-fg">
            {usePassword ? 'Your password' : 'A code from your authenticator app'}
          </label>
          <input
            id="mfa-proof"
            type={usePassword ? 'password' : 'text'}
            value={proof}
            onChange={(e) => setProof(usePassword ? e.target.value : sixDigits(e.target.value))}
            inputMode={usePassword ? undefined : 'numeric'}
            autoComplete={usePassword ? 'current-password' : 'one-time-code'}
            className={`input max-w-xs ${usePassword ? '' : 'font-mono tracking-widest'}`}
          />
          <button
            type="button"
            onClick={() => { setUsePassword(!usePassword); setProof(''); }}
            className="block text-[12px] font-medium text-accent hover:text-accent-hover"
          >
            {usePassword ? 'Use a code instead' : 'Lost your phone? Use your password instead'}
          </button>
          <div className="flex gap-2">
            <button type="submit" disabled={busy || !proof} className="btn-danger">
              Turn off two-step sign-in
            </button>
            <button type="button" onClick={() => { setDisabling(false); setProof(''); }} className="btn-ghost">
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

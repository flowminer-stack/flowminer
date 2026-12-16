import { useState, type FormEvent } from 'react';
import { ShieldCheck, ShieldOff } from 'lucide-react';
import { auth as authApi, mfa as mfaApi } from '@/api/client';
import type { MfaEnrollment } from '@/types';
import { useAuthStore, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import CopyField from '@/components/common/CopyField';
import { Button, Card, CardBody, CardHeader, Pill } from '@/components/ui';
import { Field, useSelfServiceLock } from './fields';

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
  const lock = useSelfServiceLock();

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
    <Card aria-labelledby="mfa-h">
      <CardHeader
        id="mfa-h"
        title={
          <span className="flex items-center gap-2">
            Two-step sign-in
            <Pill tone={enabled ? 'success' : 'neutral'} dot>
              {enabled ? 'On' : 'Off'}
            </Pill>
          </span>
        }
        subtitle="Sign-in also asks for a 6-digit code from an authenticator app, such as 1Password or Google Authenticator."
        action={
          <>
            {!enabled && !enrollment && (
              <Button
                onClick={start}
                disabled={!!lock || busy}
                title={lock ?? undefined}
                icon={<ShieldCheck size={14} />}
              >
                Set up
              </Button>
            )}
            {enabled && !disabling && (
              <Button
                onClick={() => {
                  setDisabling(true);
                  setError(null);
                }}
                disabled={!!lock}
                title={lock ?? undefined}
                icon={<ShieldOff size={14} />}
              >
                Turn off
              </Button>
            )}
          </>
        }
        divider={!!(enrollment || disabling || error)}
      />

      {error && (
        <p className="px-5 pt-4 text-[12px] text-danger" role="alert">
          {error}
        </p>
      )}

      {enrollment && (
        <CardBody>
          <form onSubmit={confirm} className="grid gap-5 sm:grid-cols-[auto,1fr]">
            {enrollment.qr_svg ? (
              <img
                src={enrollment.qr_svg}
                alt="QR code for your authenticator app"
                className="h-40 w-40 rounded-lg border border-line bg-white p-1"
              />
            ) : null}
            <div className="flex flex-col gap-4">
              <div>
                <p className="text-[13px] font-medium text-fg">1. Scan the code with your authenticator app</p>
                <p className="mt-1 text-[12px] text-fg-muted">Can't scan it? Type this key into the app instead.</p>
                <div className="mt-2">
                  <CopyField value={enrollment.secret} label="setup key" />
                </div>
              </div>
              <Field id="mfa-setup-code" label="2. Enter the 6-digit code the app shows">
                <input
                  value={code}
                  onChange={(e) => setCode(sixDigits(e.target.value))}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="123456"
                  className="input max-w-[10rem] font-mono tracking-widest"
                />
              </Field>
              <div className="flex gap-2">
                <Button type="submit" variant="primary" disabled={busy || code.length !== 6}>
                  Turn on
                </Button>
                <Button variant="ghost" onClick={() => setEnrollment(null)}>
                  Cancel
                </Button>
              </div>
            </div>
          </form>
        </CardBody>
      )}

      {disabling && (
        <CardBody>
          <form onSubmit={turnOff} className="flex flex-col gap-3">
            <Field id="mfa-proof" label={usePassword ? 'Your password' : 'A code from your authenticator app'}>
              <input
                type={usePassword ? 'password' : 'text'}
                value={proof}
                onChange={(e) => setProof(usePassword ? e.target.value : sixDigits(e.target.value))}
                inputMode={usePassword ? undefined : 'numeric'}
                autoComplete={usePassword ? 'current-password' : 'one-time-code'}
                className={`input max-w-xs ${usePassword ? '' : 'font-mono tracking-widest'}`}
              />
            </Field>
            <button
              type="button"
              onClick={() => {
                setUsePassword(!usePassword);
                setProof('');
              }}
              className="self-start text-[12px] font-medium text-fg-secondary underline decoration-line-strong underline-offset-2 hover:text-fg"
            >
              {usePassword ? 'Use a code instead' : 'Lost your phone? Use your password instead'}
            </button>
            <div className="flex gap-2">
              <button type="submit" disabled={busy || !proof} className="btn-danger">
                Turn off two-step sign-in
              </button>
              <Button
                variant="ghost"
                onClick={() => {
                  setDisabling(false);
                  setProof('');
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        </CardBody>
      )}
    </Card>
  );
}

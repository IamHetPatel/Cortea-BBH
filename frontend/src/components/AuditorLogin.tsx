import React, { useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  FastForward,
  KeyRound,
  Lock,
  Mail,
  MessageCircle,
  MessageSquare,
  Phone,
  PhoneCall,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { api, generatePkcePair } from '../api';
import type { AuditorUser, AuthConfig, OAuthAuthorizeResponse, VonageChannel } from '../types';
import { VouchIcon } from './VouchIcon';

interface AuditorLoginProps {
  authConfig: AuthConfig | null;
  onAuthenticated: (user: AuditorUser, accessToken: string) => void;
}

const CHANNEL_OPTIONS: {
  id: VonageChannel;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { id: 'sms', label: 'SMS', icon: MessageSquare },
  { id: 'voice', label: 'Voice Call', icon: PhoneCall },
  { id: 'whatsapp', label: 'WhatsApp', icon: MessageCircle },
  { id: 'email', label: 'Email', icon: Mail },
];

const CHANNEL_LABELS: Record<VonageChannel, string> = {
  sms: 'SMS',
  voice: 'Voice Call',
  whatsapp: 'WhatsApp',
  email: 'Email',
};

export const AuditorLogin: React.FC<AuditorLoginProps> = ({ authConfig, onAuthenticated }) => {
  const [step, setStep] = useState<'identify' | 'verify'>('identify');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [channel, setChannel] = useState<VonageChannel>('sms');

  const [challenge, setChallenge] = useState<OAuthAuthorizeResponse | null>(null);
  const [pkceVerifier, setPkceVerifier] = useState<string>('');
  const [otpCode, setOtpCode] = useState('');

  const [submitting, setSubmitting] = useState(false);
  const [resending, setResending] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const codeLength = authConfig?.code_length ?? 6;
  const vonageReady = authConfig ? authConfig.vonage_configured : true;
  const devSkipEnabled = authConfig ? authConfig.dev_skip_enabled : true;
  const isEmailChannel = channel === 'email';

  const handleStartVerification = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const trimmedName = name.trim();
    const trimmedPhone = phone.trim();
    const trimmedEmail = email.trim();

    if (trimmedName.length < 2) {
      setError('Please enter your full auditor name.');
      return;
    }
    if (isEmailChannel) {
      if (!trimmedEmail || !trimmedEmail.includes('@')) {
        setError('Please enter a valid email address for email verification.');
        return;
      }
    } else if (!trimmedPhone) {
      setError('Please enter your phone number in international format (e.g. +491701234567).');
      return;
    }

    setSubmitting(true);
    try {
      const pkce = await generatePkcePair();
      const res = await api.auth.authorize({
        name: trimmedName,
        email: trimmedEmail,
        phone: isEmailChannel ? '' : trimmedPhone,
        channel,
        state: pkce.state,
        code_challenge: pkce.challenge,
        code_challenge_method: pkce.method,
      });
      setPkceVerifier(pkce.verifier);
      setChallenge(res);
      setOtpCode('');
      setStep('verify');
    } catch (err: any) {
      setError(err?.message || 'Failed to start Vonage verification.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleVerifyCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challenge) return;
    setError(null);
    const cleaned = otpCode.trim();
    if (cleaned.length < 4) {
      setError(`Please enter the ${codeLength}-digit verification code sent by Vonage.`);
      return;
    }

    setSubmitting(true);
    try {
      const verified = await api.auth.verify({
        request_id: challenge.request_id,
        state: challenge.state,
        code: cleaned,
      });
      const tokenRes = await api.auth.exchangeToken({
        grant_type: 'authorization_code',
        code: verified.code,
        code_verifier: pkceVerifier || undefined,
      });
      onAuthenticated(tokenRes.user, tokenRes.access_token);
    } catch (err: any) {
      setError(err?.message || 'Verification failed. Please check the code and try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleResend = async () => {
    if (!challenge) return;
    setResending(true);
    setError(null);
    try {
      const next = await api.auth.resend({
        request_id: challenge.request_id,
        state: challenge.state,
        channel,
      });
      setChallenge(next);
      setOtpCode('');
    } catch (err: any) {
      setError(err?.message || 'Could not resend verification code.');
    } finally {
      setResending(false);
    }
  };

  const handleDevSkip = async () => {
    setSkipping(true);
    setError(null);
    try {
      const res = await api.auth.devSkip({
        name: name.trim() || 'Dev Auditor',
        email: email.trim() || 'dev.auditor@vouch.local',
      });
      onAuthenticated(res.user, res.access_token);
    } catch (err: any) {
      setError(err?.message || 'Development skip auth is unavailable.');
    } finally {
      setSkipping(false);
    }
  };

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center bg-[#FAFAF9] px-5 py-12 text-stone-900">
      <div className="w-full max-w-md">
        {/* Brand Header */}
        <div className="mb-6 text-center">
          <div className="mx-auto inline-flex items-center gap-2 rounded-full border border-stone-200 bg-white px-3 py-1 text-xs font-medium text-stone-700 shadow-2xs">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
            <span>Vonage OAuth · Central Auditor Gate</span>
          </div>
          <div className="mt-4 flex items-center justify-center gap-2.5">
            <VouchIcon className="h-9 w-9 shrink-0 shadow-2xs" />
            <h1 className="font-editorial text-3xl font-medium tracking-tight text-stone-900">
              Vouch
            </h1>
          </div>
          <p className="mt-1.5 text-sm leading-relaxed text-stone-500">
            Authenticate as an <span className="font-medium text-stone-800">Auditor</span> via Vonage
            Verify v2 to access engagement ledgers, PBC records, and case dossiers.
          </p>
        </div>

        {/* Auth Card */}
        <div className="rounded-xl border border-stone-200 bg-white p-6 shadow-xs">
          {/* Role & Protocol strip */}
          <div className="mb-5 flex items-center justify-between rounded-lg border border-stone-100 bg-stone-50 px-3 py-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-stone-700">
              <Lock className="h-3.5 w-3.5 text-stone-500" />
              Role: <span className="rounded bg-stone-900 px-1.5 py-0.5 text-[11px] text-white">Auditor</span>
            </span>
            <span className="font-mono text-[11px] text-stone-500">
              {authConfig?.sandbox_mode ? 'Vonage Sandbox' : 'OAuth 2.0 + PKCE'}
            </span>
          </div>

          {!vonageReady && (
            <div className="mb-4 flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              <div>
                <p className="font-medium">Vonage credentials not configured yet</p>
                <p className="mt-0.5 text-amber-800">
                  Add <code className="font-mono">VONAGE_APPLICATION_ID</code> +{' '}
                  <code className="font-mono">VONAGE_PRIVATE_KEY_PATH</code> (or{' '}
                  <code className="font-mono">VONAGE_API_KEY</code> /{' '}
                  <code className="font-mono">VONAGE_API_SECRET</code>) to <code className="font-mono">.env</code> and restart.
                  {devSkipEnabled ? ' For local development, use Skip auth in the bottom left.' : ''}
                </p>
              </div>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          {step === 'identify' ? (
            <form onSubmit={handleStartVerification} className="space-y-4">
              <div>
                <label htmlFor="auditor-name" className="block text-xs font-medium text-stone-700">
                  Auditor Full Name
                </label>
                <input
                  id="auditor-name"
                  type="text"
                  required
                  autoComplete="name"
                  placeholder="e.g. Elena Richter"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none"
                />
              </div>

              <div>
                <span className="block text-xs font-medium text-stone-700">Verification Channel</span>
                <div className="mt-1.5 grid grid-cols-2 gap-2">
                  {CHANNEL_OPTIONS.map((opt) => {
                    const Icon = opt.icon;
                    const active = channel === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => {
                          setChannel(opt.id);
                          setError(null);
                        }}
                        className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
                          active
                            ? 'border-stone-900 bg-stone-900 text-white'
                            : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400 hover:text-stone-900'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              {isEmailChannel ? (
                <div>
                  <label htmlFor="auditor-email" className="block text-xs font-medium text-stone-700">
                    Email Address
                  </label>
                  <div className="relative mt-1">
                    <Mail className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-stone-400" />
                    <input
                      id="auditor-email"
                      type="email"
                      required
                      autoComplete="email"
                      placeholder="auditor@firm.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="w-full rounded-lg border border-stone-200 bg-white py-2 pr-3 pl-9 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none"
                    />
                  </div>
                  <p className="mt-1 text-[11px] text-stone-400">
                    Vonage will send a one-time {codeLength}-digit verification code to your inbox.
                  </p>
                </div>
              ) : (
                <>
                  <div>
                    <label htmlFor="auditor-phone" className="block text-xs font-medium text-stone-700">
                      Phone Number (E.164)
                    </label>
                    <div className="relative mt-1">
                      <Phone className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-stone-400" />
                      <input
                        id="auditor-phone"
                        type="tel"
                        required
                        autoComplete="tel"
                        placeholder="+491701234567"
                        value={phone}
                        onChange={(e) => setPhone(e.target.value)}
                        className="w-full rounded-lg border border-stone-200 bg-white py-2 pr-3 pl-9 font-mono text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none"
                      />
                    </div>
                    <p className="mt-1 text-[11px] text-stone-400">
                      Include country code. Vonage will send a {codeLength}-digit code via {CHANNEL_LABELS[channel]}.
                    </p>
                  </div>

                  <div>
                    <label htmlFor="auditor-email" className="block text-xs font-medium text-stone-700">
                      Work Email <span className="font-normal text-stone-400">(optional)</span>
                    </label>
                    <input
                      id="auditor-email"
                      type="email"
                      autoComplete="email"
                      placeholder="auditor@firm.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-stone-200 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none"
                    />
                  </div>
                </>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-lg bg-stone-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
              >
                {submitting ? `Sending ${CHANNEL_LABELS[channel]} Code...` : 'Continue with Vonage 2FA'}
              </button>
            </form>
          ) : (
            <form onSubmit={handleVerifyCode} className="space-y-4">
              <div className="rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2.5 text-xs text-stone-700">
                <p>
                  Enter the <span className="font-medium">{codeLength}-digit</span> code sent via{' '}
                  <span className="font-medium">
                    {challenge ? CHANNEL_LABELS[challenge.channel] : CHANNEL_LABELS[channel]}
                  </span>{' '}
                  to{' '}
                  <span className="font-mono font-medium text-stone-900">
                    {challenge?.masked_destination || challenge?.masked_phone}
                  </span>
                  .
                </p>
                {challenge?.sandbox && (
                  <p className="mt-1 font-mono text-[11px] text-emerald-700">
                    Sandbox mode: use verification code 123456
                  </p>
                )}
              </div>

              <div>
                <label htmlFor="vonage-otp" className="block text-xs font-medium text-stone-700">
                  Vonage Verification Code
                </label>
                <div className="relative mt-1">
                  <KeyRound className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-stone-400" />
                  <input
                    id="vonage-otp"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    autoFocus
                    maxLength={10}
                    placeholder={'0'.repeat(codeLength)}
                    value={otpCode}
                    onChange={(e) => setOtpCode(e.target.value.replace(/\s+/g, ''))}
                    className="w-full rounded-lg border border-stone-200 bg-white py-2.5 pr-3 pl-9 font-mono text-base tracking-[0.25em] text-stone-900 placeholder:text-stone-300 focus:border-stone-900 focus:outline-none"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-lg bg-stone-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
              >
                {submitting ? 'Verifying & Issuing Token...' : 'Verify & Enter Workbench'}
              </button>

              <div className="flex items-center justify-between pt-1 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setStep('identify');
                    setError(null);
                  }}
                  className="inline-flex items-center gap-1 text-stone-500 hover:text-stone-900"
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  Change channel
                </button>
                <button
                  type="button"
                  onClick={handleResend}
                  disabled={resending}
                  className="inline-flex items-center gap-1 font-medium text-stone-600 hover:text-stone-900 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${resending ? 'animate-spin' : ''}`} />
                  {resending ? 'Resending...' : 'Resend code'}
                </button>
              </div>
            </form>
          )}
        </div>

        <p className="mt-4 text-center text-[11px] text-stone-400">
          All forensic API endpoints require a signed Auditor OAuth token.
        </p>
      </div>

      {/* Development Side Door: Bottom-left Skip Auth Button */}
      {devSkipEnabled && (
        <button
          type="button"
          onClick={handleDevSkip}
          disabled={skipping}
          data-testid="dev-skip-auth"
          title="Development side door: issue a local Dev Auditor session without calling Vonage"
          className="fixed bottom-4 left-4 z-50 inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white/95 px-3 py-1.5 text-xs font-medium text-stone-600 shadow-xs backdrop-blur transition hover:border-stone-500 hover:text-stone-900 disabled:opacity-50"
        >
          <FastForward className="h-3.5 w-3.5 text-stone-500" />
          <span>{skipping ? 'Skipping auth...' : 'Skip auth'}</span>
        </button>
      )}
    </div>
  );
};

/**
 * Email Worker for compras@kran.superx.cl.
 *
 * Each message forwarded to the address is posted, raw, to the inventory app
 * (WEBHOOK_URL) with an HMAC-SHA256 signature over "<timestamp>.<body>". The app
 * filters and analyzes it; this Worker only screens senders and delivers.
 *
 * When the app is unreachable (the home server is off), the message waits in KV
 * for at most 7 days and the cron retries it every 15 minutes. Nothing is kept
 * after a successful delivery.
 */

interface Env {
	WEBHOOK_URL: string;
	WEBHOOK_SECRET: string;
	/** Comma-separated: full addresses (yo@gmail.com) or whole domains (@google.com). */
	ALLOWED_SENDERS: string;
	PENDING: KVNamespace;
}

const MAX_BYTES = 10 * 1024 * 1024;
const PENDING_TTL_SECONDS = 7 * 24 * 3600;
const PENDING_PREFIX = "pending:";
// 400 (unparseable) and 413 (too large) will never succeed: retrying only fills KV.
const PERMANENT_FAILURES = new Set([400, 413]);

class PermanentFailure extends Error {}

function parseAllowed(value: string | undefined): string[] {
	return (value ?? "")
		.split(",")
		.map((s) => s.trim().toLowerCase())
		.filter(Boolean);
}

function bareAddress(value: string | null | undefined): string | null {
	if (!value) return null;
	const match = value.match(/<([^>]+)>/) ?? value.match(/([^\s<>",;]+@[^\s<>",;]+)/);
	return match ? match[1].trim().toLowerCase() : null;
}

function isAllowed(address: string | null, allowed: string[]): boolean {
	if (!address) return false;
	return allowed.some((rule) => (rule.startsWith("@") ? address.endsWith(rule) : address === rule));
}

/**
 * The forwarder, not the merchant, is what is checked: the envelope sender of a manual
 * forward, or the first address of X-Forwarded-For that Gmail adds to filter forwards.
 */
export function senderAllowed(message: ForwardableEmailMessage, allowed: string[]): boolean {
	const candidates = [
		bareAddress(message.from),
		bareAddress(message.headers.get("x-forwarded-for")?.split(/\s+/)[0]),
		bareAddress(message.headers.get("from")),
	];
	return candidates.some((address) => isAllowed(address, allowed));
}

function hex(buffer: ArrayBuffer): string {
	return [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function sign(secret: string, timestamp: string, body: Uint8Array): Promise<string> {
	const encoder = new TextEncoder();
	const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, [
		"sign",
	]);
	const prefix = encoder.encode(`${timestamp}.`);
	const data = new Uint8Array(prefix.length + body.length);
	data.set(prefix);
	data.set(body, prefix.length);
	return hex(await crypto.subtle.sign("HMAC", key, data));
}

async function deliver(raw: Uint8Array, env: Env): Promise<void> {
	const timestamp = Math.floor(Date.now() / 1000).toString();
	const response = await fetch(env.WEBHOOK_URL, {
		method: "POST",
		headers: {
			"Content-Type": "message/rfc822",
			"X-Inventory-Timestamp": timestamp,
			"X-Inventory-Signature": await sign(env.WEBHOOK_SECRET, timestamp, raw),
		},
		body: raw,
	});
	if (response.ok) return;
	const detail = `${response.status} ${(await response.text()).slice(0, 200)}`;
	if (PERMANENT_FAILURES.has(response.status)) throw new PermanentFailure(detail);
	throw new Error(detail);
}

async function readRaw(stream: ReadableStream<Uint8Array>): Promise<Uint8Array> {
	return new Uint8Array(await new Response(stream).arrayBuffer());
}

export default {
	async email(message: ForwardableEmailMessage, env: Env): Promise<void> {
		if (message.rawSize > MAX_BYTES) {
			message.setReject("Message too large");
			return;
		}
		const allowed = parseAllowed(env.ALLOWED_SENDERS);
		if (!senderAllowed(message, allowed)) {
			// An empty list rejects everything: a missing secret must not open the address to anyone.
			message.setReject("Sender not allowed");
			return;
		}

		const raw = await readRaw(message.raw);
		try {
			await deliver(raw, env);
		} catch (error) {
			if (error instanceof PermanentFailure) {
				console.error("App refused the message for good:", error.message);
				return;
			}
			const key = `${PENDING_PREFIX}${Date.now()}:${crypto.randomUUID()}`;
			await env.PENDING.put(key, raw, { expirationTtl: PENDING_TTL_SECONDS });
			console.warn("App unreachable, message queued:", key, String(error));
		}
	},

	async scheduled(_controller: ScheduledController, env: Env): Promise<void> {
		const { keys } = await env.PENDING.list({ prefix: PENDING_PREFIX, limit: 50 });
		for (const { name } of keys) {
			const raw = await env.PENDING.get(name, "arrayBuffer");
			if (!raw) continue;
			try {
				await deliver(new Uint8Array(raw), env);
				await env.PENDING.delete(name);
			} catch (error) {
				if (error instanceof PermanentFailure) {
					console.error("Dropping queued message the app refuses:", name, error.message);
					await env.PENDING.delete(name);
					continue;
				}
				// Still down: keep the rest for the next run, in order.
				console.warn("App still unreachable:", String(error));
				return;
			}
		}
	},
} satisfies ExportedHandler<Env>;

// Contract-shaped sample data for VITE_USE_MOCK=1 (no backend needed).

const now = new Date().toISOString();

export const metrics = {
  total: 6,
  contacted: 5,
  contacted_within_30min: 4,
  resolved: 3,
  rto: 1,
  no_reply: 1,
  opted_out: 1,
  handed_off: 1,
  rescued: 2,
  rescue_rate: 0.6667,
  median_time_to_resolve_minutes: 20,
  cost_total_paise: 150,
  cost_per_rescue_paise: 75,
  double_write_count: 0,
  incidents: 1,
  value_rescued_inr: 350,
  rescue_rate_percent: 66.7,
};

export const config = {
  brands: ["Wakefit", "Plum", "Boat"],
  reason_codes: [
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "FUTURE_DELIVERY_REQUESTED",
    "CUSTOMER_REFUSED",
    "COD_NOT_READY",
  ],
  states: [
    "new",
    "contacted",
    "in_progress",
    "resolved",
    "no_reply",
    "opted_out",
    "closed_polite",
    "handed_off",
  ],
  languages: ["en", "hinglish", "hi", "ta"],
  slots: ["morning", "afternoon", "evening"],
  valid_dates: ["2026-12-25", "2026-12-26", "2026-12-28"],
  rto_window_hours: 24,
  rto_cost_inr: 175,
};

const rows = [
  {
    id: "conv_demo0001",
    awb: "DLVDEMO100001",
    brand: "Wakefit",
    reason_code: "ADDRESS_ISSUE",
    customer_name: "Asha Rao",
    phone: "9000000001",
    language: "en",
    state: "in_progress",
    outcome: null,
    handoff: true,
    bot_paused: true,
    opted_out: false,
    rto_deadline_at: "2026-12-25T14:00:00+00:00",
    last_message_preview: "Flat 302, Shanti Apartments, Sector 21",
    needs_attention: true,
  },
  {
    id: "conv_demo0002",
    awb: "DLVDEMO100002",
    brand: "Plum",
    reason_code: "CUSTOMER_NOT_REACHABLE",
    customer_name: "Ravi Kumar",
    phone: "9000000002",
    language: "hinglish",
    state: "resolved",
    outcome: "reattempt",
    handoff: false,
    bot_paused: false,
    opted_out: false,
    rto_deadline_at: "2026-12-26T10:00:00+00:00",
    last_message_preview: "Your reattempt is booked for morning.",
    needs_attention: false,
  },
];

export function queue(filters = {}) {
  let items = rows.slice();
  if (filters.state) items = items.filter((r) => r.state === filters.state);
  if (filters.brand) items = items.filter((r) => r.brand === filters.brand);
  if (filters.needs_attention === "true") items = items.filter((r) => r.needs_attention);
  if (filters.q) {
    const q = filters.q.toLowerCase();
    items = items.filter(
      (r) => r.awb.toLowerCase().includes(q) || r.customer_name.toLowerCase().includes(q)
    );
  }
  return { items };
}

export function conversation(id) {
  const row = rows.find((r) => r.id === id) || rows[0];
  return {
    conversation: {
      ...row,
      city: "Pune",
      reminder_sent: false,
      opened_at: now,
      resolved_at: null,
    },
    messages: [
      { id: 1, direction: "out", sender: "bot", text: "Hello! Your delivery could not be completed. Can we book a new slot?", created_at: now },
      { id: 2, direction: "in", sender: "customer", text: "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038", created_at: now },
    ],
    actions: [
      {
        id: "act_demo0001",
        type: "reattempt",
        payload: { date: "2026-12-26", slot: "morning", note: "" },
        status: "confirmed",
        detail: "confirmed",
        readback: { status: "REATTEMPT_SCHEDULED", next_attempt: { date: "2026-12-26", slot: "morning" } },
        idempotency_key: "DLVDEMO100001:reattempt:abc123",
        attempt_count: 1,
        created_at: now,
        updated_at: now,
      },
    ],
    incidents: [{ id: 1, kind: "promise_blocked", detail: "promise", created_at: now }],
  };
}

export const chat = {
  messages: [
    { sender: "bot", text: "Hello! Your delivery could not be completed. Reply here to fix it.", created_at: now },
    { sender: "customer", text: "Yes, tomorrow morning works", created_at: now },
    { sender: "bot", text: "Confirm: 2026-12-26 (Saturday) morning. Reply YES to book.", created_at: now },
  ],
  state: "in_progress",
  language: "en",
  brand: "Wakefit",
};

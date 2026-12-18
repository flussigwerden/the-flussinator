/* Discord-flavoured live previews for every module. */

import { icon } from "./icons.js";
import { clockTime, esc, formatNumber } from "./ui.js";

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

export function findChannel(data, id) {
  return (data.channels || []).find((channel) => String(channel.id) === String(id));
}

export function channelName(data, id, fallback = "general") {
  return findChannel(data, id)?.name || fallback;
}

export function roleName(data, id, fallback = "Member") {
  return (data.roles || []).find((role) => String(role.id) === String(id))?.name || fallback;
}

function roleColor(data, id, fallback = "#c8f56a") {
  return (data.roles || []).find((role) => String(role.id) === String(id))?.color || fallback;
}

function color(value, fallback = "#c8f56a") {
  return HEX_RE.test(String(value || "")) ? String(value) : fallback;
}

function mention(name) {
  return `<span class="mention">@${esc(name)}</span>`;
}

function channelTag(name) {
  return `<span class="chan">#${esc(name)}</span>`;
}

function templateHtml(template, vars = {}) {
  let text = esc(template || "");
  for (const [key, value] of Object.entries(vars)) {
    text = text.split(`{${key}}`).join(value);
  }
  return text
    .replace(/&lt;#([\w-]+)&gt;/g, '<span class="chan">#$1</span>')
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/__(.+?)__/g, "<u>$1</u>")
    .replace(/`([^`]+)`/g, '<span class="dc-code">$1</span>');
}

function varsFor(data, overrides = {}) {
  return {
    user: mention("Mika"),
    username: "Mika",
    server: esc(data.guild?.name || "THE FLUSSINATOR HQ"),
    member_count: formatNumber(data.guild?.member_count || 48214),
    ...overrides,
  };
}

/* ---------------------------------------------------------- primitives */

export function dcWindow({ channel, kind = "text", children, right = true, typing = "" }) {
  const barIcon = kind === "voice" ? "volume" : kind === "dm" ? "mail" : "hash";
  return `
    <div class="dc-window">
      <div class="dc-bar">
        ${icon(barIcon, 13)}
        <span>${esc(channel)}</span>
        ${
          right
            ? `<span class="dc-bar-right">${icon("bell", 12)}${icon("users", 12)}${icon("search", 12)}${icon("inbox", 12)}</span>`
            : ""
        }
      </div>
      <div class="dc-content">${children}</div>
      ${
        typing
          ? `<div class="dc-typing"><i></i><i></i><i></i><span>${esc(typing)}</span></div>`
          : ""
      }
    </div>`;
}

export function dcEmbed({ color: accent, title, description, fields = [], footer, author, authorAvatar }) {
  const inlineCount = fields.filter((field) => field.inline !== false).length;
  const oneCol = fields.length === 1 || fields.some((field) => field.inline === false);
  return `
    <div class="dc-embed" style="border-left-color:${color(accent)}">
      ${author ? `<div class="dc-embed-author">${authorAvatar ? `<span class="dc-mini-avatar"></span>` : ""}${esc(author)}</div>` : ""}
      ${title ? `<div class="dc-embed-title">${esc(title)}</div>` : ""}
      ${description ? `<div class="dc-embed-desc">${description}</div>` : ""}
      ${
        fields.length
          ? `<div class="dc-embed-fields ${oneCol ? "one-col" : ""}">
              ${fields
                .map(
                  (field) => `<div class="dc-embed-field">
                    <span>${esc(field.name)}</span>
                    <p>${field.value}</p>
                  </div>`
                )
                .join("")}
            </div>`
          : ""
      }
      ${
        footer
          ? `<div class="dc-embed-footer"><span>${esc(footer)}</span><span class="dc-footer-dot"></span><span>Today</span></div>`
          : ""
      }
    </div>`;
}

export function dcMessage({
  name = "THE FLUSSINATOR.",
  bot = true,
  avatar = "bot",
  avatarText = "TF",
  text = "",
  embed = "",
  extra = "",
  time = "09:41",
  actions = [],
  reactions = [],
  mentions = "",
}) {
  return `
    <div class="dc-msg">
      <div class="dc-avatar ${avatar}">${esc(avatarText)}</div>
      <div class="dc-msg-body">
        <div class="dc-msg-head">
          <span class="dc-name">${esc(name)}</span>
          ${bot ? `<span class="dc-bot-tag">BOT</span>` : ""}
          <span class="dc-time">Today at ${esc(time)}</span>
        </div>
        ${text ? `<div class="dc-text">${text}</div>` : ""}
        ${mentions}
        ${embed}
        ${extra}
        ${
          actions.length
            ? `<div class="dc-actions">${actions
                .map(
                  (action) =>
                    `<span class="dc-button ${esc(action.style || "")}">${action.emoji ? `${esc(action.emoji)} ` : ""}${esc(action.label)}</span>`
                )
                .join("")}</div>`
            : ""
        }
        ${
          reactions.length
            ? `<div class="dc-reactions">${reactions
                .map(
                  (reaction) =>
                    `<span class="dc-reaction ${reaction.me ? "me" : ""}"><span>${esc(reaction.emoji)}</span>${esc(reaction.count ?? 1)}</span>`
                )
                .join("")}</div>`
            : ""
        }
      </div>
    </div>`;
}

function dmLabel() {
  return `<div class="mono-label" style="margin:10px 2px 5px">Direct message</div>`;
}

function emptyState(title, detail) {
  return `<div class="dc-empty">${icon("message", 20)}<strong style="color:#dbdee1;font-weight:600">${esc(title)}</strong><span>${esc(detail)}</span></div>`;
}

function pausedNote(config) {
  return config.enabled
    ? ""
    : `<div class="dc-empty" style="padding:10px 8px 4px">${icon("power", 15)}<span>This module is paused. Preview still reflects your saved settings.</span></div>`;
}

/* ------------------------------------------------------------ previews */

function moderationPreview(config, data) {
  const channel = channelName(data, config.log_channel, "mod-log");
  const timeout = (config.warn_thresholds || []).find((rule) => rule.action === "timeout")?.duration_minutes || 60;
  const embed = dcEmbed({
    color: "#fb7185",
    title: "Case #0143 · Warning",
    description: `Warning issued to ${mention("Mika")} by ${mention("Alex")}.`,
    fields: [
      { name: "Member", value: `${mention("Mika")} <span class="dc-code">4821…</span>` },
      { name: "Moderator", value: mention("Alex") },
      { name: "Reason", value: esc("Repeated off-topic spam in #general"), inline: false },
      { name: "Warnings", value: "2 of 5 before next action" },
      { name: "Next escalation", value: `${timeout} minute timeout`, inline: false },
    ],
    footer: "THE FLUSSINATOR Moderation · Case 0143",
  });

  let dm = "";
  if (config.dm_on_action) {
    dm = `${dmLabel()}${dcWindow({
      channel: "@Mika",
      kind: "dm",
      right: false,
      children: dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        embed: dcEmbed({
          color: "#fb7185",
          description: templateHtml(`You received a warning in **{server}**.`, {
            server: data.guild?.name || "the server",
          }),
          fields: [
            { name: "Reason", value: esc("Repeated off-topic spam"), inline: false },
            { name: "Moderator", value: mention("Alex") },
          ],
          footer: "Warnings stay on record for 30 days.",
        }),
      }),
    })}`;
  }

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children: dcMessage({ name: "THE FLUSSINATOR.", avatarText: "TF", embed, time: "09:41" }),
    })}${pausedNote(config)}${dm}`,
  };
}

function automodPreview(config, data) {
  const logChannel = channelName(data, config.log_channel, "mod-log");
  let sample = `Hello everyone!`;
  let rule = "No rule matched";
  let actionText = "Message would stay visible";

  if (config.block_invites) {
    sample = `join my server for free nitro ${channelTag("general")} discord.gg/example`;
    rule = "Discord invite link";
  } else if (config.block_links) {
    sample = `look at this https://example.com/very-long-link`;
    rule = "Link filter";
  } else if (config.block_mentions) {
    sample = `hey ${mention("Mika")} ${mention("Jules")} ${mention("Quinn")} ${mention("Ava")} ${mention("Sam")} ${mention("Noah")} check this`;
    rule = "Mass mentions";
  } else if (config.block_caps) {
    sample = `THIS IS THE BEST THING I HAVE EVER SEEN`;
    rule = "Excessive caps";
  } else if (config.bad_words_enabled) {
    sample = `totally not ${esc((config.bad_words || [])[0] || "a blocked phrase")} here`;
    rule = "Blocked phrase";
  }

  if (config.action === "timeout") {
    actionText = `${config.timeout_minutes || 10} minute timeout`;
  } else if (config.action === "warn") {
    actionText = "Warning logged";
  } else {
    actionText = "Message deleted";
  }

  const plainSample = sample.replace(/<[^>]+>/g, "");

  const intervention = dcMessage({
    name: "THE FLUSSINATOR.",
    avatarText: "TF",
    text: `I removed a message from ${mention("Mika")} in ${channelTag("general")}.`,
    embed: dcEmbed({
      color: "#fbbf24",
      title: `AutoMod · ${rule}`,
      description: `The message was removed automatically. ${config.action === "timeout" ? "A timeout was applied and the case is in the audit log." : "The case is in the audit log."}`,
      fields: [
        { name: "Rule", value: esc(rule) },
        { name: "Action", value: esc(actionText) },
        { name: "Message", value: `<span class="dc-code">${esc(plainSample.slice(0, 72))}${plainSample.length > 72 ? "…" : ""}</span>`, inline: false },
      ],
      footer: `THE FLUSSINATOR AutoMod · #${logChannel}`,
    }),
  });

  return {
    channel: logChannel,
    kind: "text",
    html: `${dcWindow({ channel: logChannel, children: intervention })}${pausedNote(config)}`,
  };
}

function welcomePreview(config, data) {
  const channel = channelName(data, config.welcome_channel, "welcome");
  const vars = varsFor(data, { member_count: formatNumber((data.guild?.member_count || 48214)) });
  const description = templateHtml(config.welcome_message, vars);
  const role = roleName(data, config.auto_role, "");
  const memberLine = role
    ? `<div class="dc-text" style="margin-top:5px;color:#949ba4;font-size:9.5px">${icon("badge", 11)} Auto-role <span class="mention">@${esc(role)}</span> applied</div>`
    : "";

  const join = config.welcome_embed
    ? dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        embed: dcEmbed({
          color: config.welcome_color,
          author: "Mika just joined",
          description,
          footer: `Member #${formatNumber(data.guild?.member_count || 48214)}`,
        }),
        extra: memberLine,
      })
    : dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        text: description,
        extra: memberLine,
      });

  let children = join;
  if (config.dm_enabled && config.dm_message) {
    children += `${dmLabel()}${dcWindow({
      channel: "@Mika",
      kind: "dm",
      right: false,
      children: dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        text: templateHtml(config.dm_message, vars),
      }),
    })}`;
  }

  let leave = "";
  if (config.leave_enabled && config.leave_message) {
    leave = `<div class="dc-divider"></div>${dcMessage({
      name: "THE FLUSSINATOR.",
      avatarText: "TF",
      text: templateHtml(config.leave_message, varsFor(data, { username: "Rowan" })),
      time: "10:02",
    })}`;
  }

  return {
    channel,
    kind: "text",
    html: `${dcWindow({ channel, children: children + leave })}${pausedNote(config)}`,
  };
}

function logsPreview(config, data) {
  const channel = channelName(data, config.log_channel, "audit-log");
  const embeds = [];
  const add = (title, description, colorValue, footer) =>
    embeds.push(
      dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        embed: dcEmbed({ color: colorValue, title, description: templateHtml(description), footer }),
      })
    );

  if (config.log_messages) {
    add(
      "Message deleted in #general",
      `**Mika**: “does anyone have the link to the event?”`,
      "#7dd3fc",
      "Message logs"
    );
  }
  if (config.log_members) {
    add("Mika joined the server", "Account created 3 years ago · Member #48,214", "#5eead4", "Member logs");
  }
  if (config.log_roles) {
    add("Role added to @Quinn", "**+ Gamer** by @Alex", "#c4b5fd", "Role logs");
  }
  if (config.log_voice) {
    add("Joined voice · Lounge", "Ava connected to **Lounge**", "#fbbf24", "Voice logs");
  }
  if (config.log_moderation) {
    add("Timeout issued to @noah", "60 minutes by @Alex · Reason: repeated warnings", "#fb7185", "Moderation logs");
  }
  if (config.log_server) {
    add("Channel created · #game-night", "Created by @Alex under **Community**", "#94a3b8", "Server logs");
  }

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children: embeds.length
        ? embeds.slice(0, 4).join("")
        : emptyState("No events selected", "Turn on a few log types to see the trail take shape."),
    })}${pausedNote(config)}`,
  };
}

function rolesPreview(config, data) {
  const rules = config.reaction_roles || [];
  const channel = channelName(data, rules[0]?.channel_id, "roles");
  const modeLabel = { toggle: "Toggle any role", add_only: "Add-only menu", unique: "One role per message" }[config.reaction_mode] || "Toggle";

  const embed = dcEmbed({
    color: "#c4b5fd",
    title: "Pick your roles",
    description: "React below to choose the roles that fit you. You can change them at any time.",
    fields: rules.map((rule) => ({
      name: `${rule.emoji || "✨"} ${rule.label || "Role"}`,
      value: `${esc(rule.description || `Grab ${roleName(data, rule.role_id, "the role")}`)}`,
    })),
    footer: `${modeLabel} · THE FLUSSINATOR Roles`,
  });

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children: rules.length
        ? dcMessage({
            name: "THE FLUSSINATOR.",
            avatarText: "TF",
            embed,
            reactions: rules.map((rule, index) => ({
              emoji: rule.emoji || "✨",
              count: [12, 8, 21, 6, 4][index % 5],
              me: index === 0,
            })),
          })
        : emptyState("No reaction roles yet", "Add a rule and pick the message it belongs to."),
    })}${pausedNote(config)}`,
  };
}

function levelingPreview(config, data) {
  const channel = channelName(data, config.announce_channel, "level-up");
  const level = 12;
  const xp = 8420;
  const vars = varsFor(data, { level: String(level) });
  const announcement = dcEmbed({
    color: "#fbbf24",
    author: "Mika leveled up!",
    description: templateHtml(config.level_up_message, vars),
    footer: `Level ${level} · ${formatNumber(xp)} XP`,
  });

  const rankCard = dcEmbed({
    color: "#c8f56a",
    title: "Mika's rank",
    description: "",
    fields: [
      { name: "Level", value: "12" },
      { name: "Rank", value: "#4" },
      { name: "Messages", value: "1,284" },
      { name: "Progress", value: `<span class="dc-code">███████░░░</span> 420 / 1,500 XP`, inline: false },
    ],
    footer: `${formatNumber(xp)} total XP`,
  });

  let prefix = "";
  let body = "";
  if (config.announce_mode === "dm") {
    prefix = dmLabel();
    body = dcWindow({
      channel: "@Mika",
      kind: "dm",
      right: false,
      children: dcMessage({ name: "THE FLUSSINATOR.", avatarText: "TF", embed: announcement }),
    });
  } else if (config.announce_mode === "channel") {
    body = dcWindow({
      channel,
      children:
        dcMessage({ name: "THE FLUSSINATOR.", avatarText: "TF", embed: announcement }) +
        `<div class="dc-divider"></div>` +
        dcMessage({
          name: "THE FLUSSINATOR.",
          avatarText: "TF",
          text: `${mention("Mika")} used <span class="dc-code">/rank</span>`,
          embed: rankCard,
        }),
    });
  } else {
    body = dcWindow({
      channel,
      children: dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        text: `${mention("Mika")} used <span class="dc-code">/rank</span>`,
        embed: rankCard,
      }),
    });
  }

  return { channel: config.announce_mode === "dm" ? "@Mika" : channel, kind: config.announce_mode === "dm" ? "dm" : "text", html: `${prefix}${body}${pausedNote(config)}` };
}

function ticketsPreview(config, data) {
  const channel = channelName(data, config.panel_channel, "open-a-ticket");
  const roles = (config.support_roles || []).map((role) => roleName(data, role)).filter(Boolean);
  const embed = dcEmbed({
    color: config.panel_color,
    title: config.panel_title,
    description: templateHtml(config.panel_message),
    fields: [
      { name: "Response time", value: "Usually within an hour" },
      { name: "Support", value: roles.length ? roles.slice(0, 3).map((name) => `@${esc(name)}`).join(" ") : "Your team" },
    ],
    footer: `${data.guild?.name || "THE FLUSSINATOR HQ"} · Support`,
  });

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children: dcMessage({
        name: "THE FLUSSINATOR.",
        avatarText: "TF",
        embed,
        actions: [{ label: config.button_label || "Open a ticket", style: "green", emoji: "🎫" }],
      }),
    })}${pausedNote(config)}`,
  };
}

function tempVoicePreview(config, data) {
  const hub = channelName(data, config.hub_channel_id, "Join to Create");
  const userName = "Mika";
  const room = (config.name_template || "🔊 {username}'s lounge").replaceAll("{username}", userName).replaceAll("{user}", userName.toLowerCase());
  const limit = Number(config.user_limit) || 0;

  return {
    channel: "Voice Hub",
    kind: "voice",
    html: `${dcWindow({
      channel: "Voice Hub",
      kind: "voice",
      children: `<div class="dc-voice-list">
        <div class="dc-voice-row hub">${icon("volume", 14)}<span>${esc(hub)}</span><span class="dc-voice-users">${icon("users", 10)} Join to create</span></div>
        <div class="dc-voice-row temp">${icon("volume", 14)}<span>${esc(room)}</span><span class="dc-voice-users"><span class="dc-mini">K</span> 1${limit ? ` / ${limit}` : ""}</span></div>
        <div class="dc-voice-row">${icon("volume", 14)}<span>Lounge</span><span class="dc-voice-users"><span class="dc-mini">A</span> 2</span></div>
        <div class="dc-voice-row">${icon("volume", 14)}<span>Game Night</span><span class="dc-voice-users">3</span></div>
      </div>
      <div class="dc-divider"></div>
      <div class="dc-text" style="padding:4px 7px;color:#949ba4;font-size:9px">Room owner: manage channels · move members</div>`,
    })}${pausedNote(config)}`,
  };
}

function customCommandsPreview(config, data) {
  const prefix = data.modules?.utility?.prefix || "!";
  const command = (config.commands || [])[0];
  if (!command) {
    return {
      channel: "general",
      kind: "text",
      html: `${dcWindow({ channel: "general", children: emptyState("No custom commands yet", "Add one to see how THE FLUSSINATOR replies.") })}${pausedNote(config)}`,
    };
  }

  const vars = varsFor(data);
  const response = templateHtml(command.response, vars);
  const reply = command.embed
    ? dcEmbed({ color: "#5eead4", description: response, footer: `${prefix}${command.name}` })
    : "";

  return {
    channel: "general",
    kind: "text",
    html: `${dcWindow({
      channel: "general",
      children:
        dcMessage({
          name: "Mika",
          bot: false,
          avatar: "blue",
          avatarText: "MI",
          text: `<span class="dc-code">${esc(prefix)}${esc(command.name)}</span>`,
          time: "09:38",
        }) +
        dcMessage({
          name: "THE FLUSSINATOR.",
          avatarText: "TF",
          text: command.embed ? "" : response,
          embed: reply,
        }),
    })}${pausedNote(config)}`,
  };
}

function embedsPreview(config, data, state) {
  const draft = state?.studio || {};
  const title = draft.title ?? "A new chapter for THE FLUSSINATOR HQ";
  const description =
    draft.description ??
    "Community night starts at **8pm**. Bring a friend, pick a voice room, and let's make something worth remembering.";
  const footer = draft.footer ?? config.default_footer;
  const accent = draft.color ?? config.default_color;
  const channel = channelName(data, config.destination_channel, "general");

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children:
        title || description
          ? dcMessage({
              name: "THE FLUSSINATOR.",
              avatarText: "TF",
              embed: dcEmbed({
                color: accent,
                title,
                description: templateHtml(description),
                footer,
              }),
            })
          : emptyState("Your embed is empty", "Type a title or description in the studio to preview it."),
    })}${pausedNote(config)}`,
  };
}

function utilityPreview(config, data) {
  const prefix = config.prefix || "!";
  const embed = dcEmbed({
    color: "#94a3b8",
    title: "THE FLUSSINATOR Help",
    description: templateHtml(
      `Your server, in perfect formation. Use slash commands anywhere, or start with **${prefix}help**.`
    ),
    fields: [
      { name: "Everyday", value: templateHtml("`/help` `/ping` `/botinfo` `/serverinfo` `/userinfo` `/avatar`"), inline: false },
      { name: "Moderation", value: templateHtml("`/warn` `/timeout` `/kick` `/ban` `/clear` `/lock`"), inline: false },
      { name: "Community", value: templateHtml("`/rank` `/leaderboard` `/embed` `/ticket-panel`"), inline: false },
    ],
    footer: `Prefix ${prefix} · ${data.guild?.name || "THE FLUSSINATOR HQ"}`,
  });

  return {
    channel: "general",
    kind: "text",
    html: `${dcWindow({
      channel: "general",
      children:
        dcMessage({
          name: "Mika",
          bot: false,
          avatar: "blue",
          avatarText: "MI",
          text: `<span class="dc-code">/help</span>`,
          time: "09:35",
        }) + dcMessage({ name: "THE FLUSSINATOR.", avatarText: "TF", embed }),
    })}${pausedNote(config)}`,
  };
}

function aiChatPreview(config, data) {
  const channels = config.channels || [];
  const channel = channelName(data, channels[0], "general");
  const memoryLine = config.memory_enabled
    ? `memory on · notes kept ${Number(config.memory_retention_days) || 90} days · /memory forget wipes it`
    : "memory off · every reply is stateless";
  const toneLine = config.adapt_tone ? "adapts to tone" : "fixed tone";
  const share = Number(config.ambient_share_percent) || 8;
  const modeLine =
    config.respond_mode === "channel"
      ? `auto-chat on · up to ${share}% when chat is rolling · quiet when slow`
      : "replies to mentions and replies only";
  const scope = channels.length ? `#${channel}${channels.length > 1 ? ` +${channels.length - 1}` : ""}` : "all channels";

  return {
    channel,
    kind: "text",
    html: `${dcWindow({
      channel,
      children:
        dcMessage({
          name: "Mika",
          bot: false,
          avatar: "blue",
          avatarText: "MI",
          text: "the flussinator what do you actually think of pineapple on pizza",
          time: "21:04",
        }) +
        dcMessage({
          name: "THE FLUSSINATOR.",
          avatarText: "TF",
          text: "it's fine. people who treat it like a personality test are the weird ones. sweet on salt is half of cooking.",
          time: "21:04",
          reactions: [{ emoji: "💀", count: 2 }],
        }) +
        dcMessage({
          name: "Mika",
          bot: false,
          avatar: "blue",
          avatarText: "MI",
          text: "lol fair. what about putting it in ramen",
          time: "21:05",
        }) +
        dcMessage({
          name: "THE FLUSSINATOR.",
          avatarText: "TF",
          text: "now you're just asking for attention. ...okay, broth likes acid. i'd try it once.",
          time: "21:05",
        }) +
        `<div class="dc-empty" style="padding:10px 8px 2px">${icon("scroll", 14)}<span>${esc(memoryLine)} · ${esc(toneLine)} · ${esc(modeLine)} · ${esc(scope)}</span></div>`,
    })}${pausedNote(config)}`,
  };
}

export function previewFor(moduleId, config, data, state) {
  switch (moduleId) {
    case "moderation":
      return moderationPreview(config, data);
    case "automod":
      return automodPreview(config, data);
    case "welcome":
      return welcomePreview(config, data);
    case "logs":
      return logsPreview(config, data);
    case "roles":
      return rolesPreview(config, data);
    case "leveling":
      return levelingPreview(config, data);
    case "tickets":
      return ticketsPreview(config, data);
    case "temp_voice":
      return tempVoicePreview(config, data);
    case "custom_commands":
      return customCommandsPreview(config, data);
    case "embeds":
      return embedsPreview(config, data, state);
    case "utility":
      return utilityPreview(config, data);
    case "ai_chat":
      return aiChatPreview(config, data);
    default:
      return {
        channel: "general",
        kind: "text",
        html: dcWindow({ channel: "general", children: emptyState("No preview", "This module has no preview yet.") }),
      };
  }
}

/* Labels used by the page header chips. */
export const TRIGGER_LABELS = {
  moderation: "Slash + prefix commands",
  automod: "Every new message",
  welcome: "Member joins · leaves",
  logs: "Server events",
  roles: "Reaction added · removed",
  leveling: "Messages with XP cooldown",
  tickets: "Panel button click",
  temp_voice: "Voice channel join · leave",
  custom_commands: "Prefix message",
  embeds: "Slash command",
  utility: "Slash + prefix commands",
};

/* THE FLUSSINATOR dashboard module metadata and form schema.
 * The server owns defaults/validation; this file owns presentation only.
 */

export const MODULE_GROUPS = [
  { id: "protection", label: "Protection", modules: ["moderation", "automod", "logs"] },
  { id: "engagement", label: "Engagement", modules: ["welcome", "leveling", "roles", "custom_commands", "embeds"] },
  { id: "intelligence", label: "Intelligence", modules: ["ai_chat"] },
  { id: "support", label: "Support", modules: ["tickets", "temp_voice"] },
  { id: "core", label: "Core", modules: ["utility"] },
];

const channelSelect = (key, label, desc, opts = {}) => ({
  key,
  label,
  desc,
  type: "select",
  source: opts.voice ? "voice-channels" : opts.category ? "categories" : "text-channels",
  half: opts.half ?? true,
  ...opts,
});

const roleSelect = (key, label, desc, opts = {}) => ({
  key,
  label,
  desc,
  type: "select",
  source: "roles",
  half: opts.half ?? true,
  ...opts,
});

const toggle = (key, label, desc) => ({ key, label, desc, type: "toggle" });

export const MODULES = {
  moderation: {
    id: "moderation",
    name: "Moderation",
    short: "Warnings, timeouts, kicks and channel controls.",
    description: "Give your team a clean set of moderation tools with escalating warnings and a searchable audit trail.",
    group: "Protection",
    icon: "shield",
    tone: "rose",
    triggers: "Slash + prefix commands",
    commands: ["/warn", "/warnings", "/timeout", "/kick", "/ban", "/clear", "/slowmode", "/lock"],
    permissions: ["Kick Members", "Ban Members", "Moderate Members", "Manage Messages"],
    tip: "Warning thresholds are checked after every new warning. Use the log channel to keep every case in one place.",
    sections: [
      {
        id: "behavior",
        title: "Action behavior",
        desc: "How THE FLUSSINATOR handles confirmations, DMs and logs.",
        fields: [
          toggle("dm_on_action", "DM members on action", "Send a short, private explanation when a member is warned, timed out, kicked or banned."),
          toggle("require_reason", "Require a reason", "Moderators must provide a reason for every warn, timeout, kick and ban."),
          toggle("delete_command", "Delete the command message", "Remove the invoking message after a successful moderation action."),
          channelSelect("log_channel", "Mod log channel", "Every case is written here with the moderator, reason and outcome."),
        ],
      },
      {
        id: "escalation",
        title: "Warn escalation",
        desc: "Automatic consequences at specific warning counts.",
        fields: [
          {
            key: "warn_thresholds",
            type: "list",
            label: "Escalation rules",
            desc: "When a member reaches a warning count, THE FLUSSINATOR applies the matching action.",
            add_label: "Add escalation rule",
            max: 8,
            item_title: (item) => `${item.warns || 0} warning${Number(item.warns) === 1 ? "" : "s"} → ${labelize(item.action)}`,
            new_item: () => ({ warns: 3, action: "timeout", duration_minutes: 60 }),
            fields: [
              { key: "warns", label: "Warning count", type: "number", min: 1, max: 20, half: true },
              {
                key: "action",
                label: "Action",
                type: "select",
                half: true,
                options: [
                  { value: "timeout", label: "Time out" },
                  { value: "kick", label: "Kick" },
                  { value: "ban", label: "Ban" },
                ],
              },
              { key: "duration_minutes", label: "Timeout duration", type: "number", min: 0, max: 10080, suffix: "min", half: true },
            ],
          },
        ],
      },
    ],
  },

  automod: {
    id: "automod",
    name: "AutoMod",
    short: "Filter invites, links, spam, caps and mass mentions.",
    description: "A first line of defence that quietly scans every message and only steps in when something breaks the rules.",
    group: "Protection",
    icon: "sparkles",
    tone: "amber",
    triggers: "Every new message",
    commands: ["No commands needed"],
    permissions: ["Manage Messages", "Moderate Members", "Read Message History"],
    tip: "Exempt your staff role and #staff-chat so internal conversations never trip the filters. The action applies to every enabled rule.",
    sections: [
      {
        id: "filters",
        title: "Content filters",
        desc: "Choose what THE FLUSSINATOR should catch.",
        fields: [
          toggle("block_invites", "Block Discord invites", "Remove discord.gg and discord.com/invite links from messages."),
          toggle("block_links", "Block all links", "Remove any http(s) link. Useful for raid-prone servers."),
          toggle("block_mentions", "Limit mass mentions", "Catch messages that mention too many members at once."),
          { key: "mention_limit", label: "Mention limit", desc: "A message with this many user mentions is treated as spam.", type: "number", min: 2, max: 25, half: true },
          toggle("block_caps", "Limit excessive caps", "Flag messages where most letters are uppercase."),
          { key: "caps_threshold", label: "Caps threshold", desc: "Percentage of uppercase letters before the filter triggers.", type: "slider", min: 50, max: 100, step: 5, suffix: "%" },
          toggle("bad_words_enabled", "Block phrases", "Filter words and phrases on your private blocklist."),
          {
            key: "bad_words",
            label: "Blocked phrases",
            desc: "Press Enter or comma after each phrase. Matching is case-insensitive.",
            type: "words",
            placeholder: "Type a phrase and press Enter",
          },
        ],
      },
      {
        id: "response",
        title: "Spam response",
        desc: "How quickly and how firmly AutoMod reacts.",
        fields: [
          toggle("spam_enabled", "Detect message spam", "Catch rapid-fire messages from the same member."),
          { key: "spam_messages", label: "Messages per window", type: "number", min: 2, max: 20, half: true },
          { key: "spam_seconds", label: "Window length", type: "number", min: 1, max: 30, suffix: "sec", half: true },
          {
            key: "action",
            label: "Action",
            desc: "Applied after a rule is broken. The message is always removed.",
            type: "select",
            half: true,
            options: [
              { value: "delete", label: "Delete message only" },
              { value: "warn", label: "Delete + log warning" },
              { value: "timeout", label: "Delete + time out" },
            ],
          },
          { key: "timeout_minutes", label: "Timeout length", type: "number", min: 1, max: 10080, suffix: "min", half: true },
          channelSelect("log_channel", "AutoMod log channel", "Each catch is recorded here with the rule and message preview."),
        ],
      },
      {
        id: "exemptions",
        title: "Exemptions",
        desc: "Members and channels that should never be filtered.",
        fields: [
          { key: "exempt_channels", label: "Exempt channels", desc: "Messages in these channels skip every filter.", type: "multi", source: "text-channels" },
          { key: "exempt_roles", label: "Exempt roles", desc: "Members with any of these roles skip every filter. Administrators are always exempt.", type: "multi", source: "roles" },
        ],
      },
    ],
  },

  welcome: {
    id: "welcome",
    name: "Welcome",
    short: "Greet new members and give them a soft landing.",
    description: "Make every arrival feel intentional with a polished welcome message, auto-role and optional DM.",
    group: "Engagement",
    icon: "hand",
    tone: "lime",
    triggers: "Member joins · member leaves",
    commands: ["Welcome test"],
    permissions: ["Manage Roles", "Send Messages", "Embed Links"],
    tip: "The preview on the right updates as you type. Placeholders like {user} and {server} are replaced automatically.",
    previewAction: { action: "test-welcome", label: "Send test", icon: "play" },
    sections: [
      {
        id: "greeting",
        title: "The greeting",
        desc: "What new members see when they land in your server.",
        fields: [
          channelSelect("welcome_channel", "Welcome channel", "Where THE FLUSSINATOR posts the greeting."),
          toggle("welcome_embed", "Use an embed", "A styled embed with your accent colour and the member's avatar."),
          { key: "welcome_title", label: "Embed title", type: "text", placeholder: "A new member has landed", maxlength: 256 },
          {
            key: "welcome_message",
            label: "Welcome message",
            desc: "Markdown is supported. Placeholders: {user}, {username}, {server}, {member_count}.",
            type: "textarea",
            rows: 4,
            maxlength: 2000,
          },
          { key: "welcome_color", label: "Accent colour", type: "color", half: true },
          { ...roleSelect("auto_role", "Auto-role", "Applied as soon as the member joins."), include_none: true, none_label: "No auto-role" },
        ],
      },
      {
        id: "dm",
        title: "Direct message",
        desc: "A quieter, personal welcome in their DMs.",
        fields: [
          toggle("dm_enabled", "Send a welcome DM", "Only works when the member accepts DMs from server members."),
          {
            key: "dm_message",
            label: "DM message",
            type: "textarea",
            rows: 3,
            placeholder: "Hey {username}, welcome to {server}!",
            maxlength: 2000,
          },
        ],
      },
      {
        id: "farewell",
        title: "Farewell",
        desc: "Acknowledge members who leave without making a scene.",
        fields: [
          toggle("leave_enabled", "Send a leave message", "Post a short note when someone leaves the server."),
          channelSelect("leave_channel", "Leave channel", "Often the same as your welcome channel."),
          { key: "leave_message", label: "Leave message", type: "textarea", rows: 2, maxlength: 2000 },
        ],
      },
    ],
  },

  logs: {
    id: "logs",
    name: "Server Logs",
    short: "A clean audit trail for everything that changes.",
    description: "Keep a searchable record of deleted messages, member changes, moderation and role updates.",
    group: "Protection",
    icon: "scroll",
    tone: "blue",
    triggers: "Server events",
    commands: ["No commands needed"],
    permissions: ["View Audit Log", "Read Message History", "Send Messages"],
    tip: "Use a private staff channel for logs. THE FLUSSINATOR ignores bots and your chosen channels so the trail stays readable.",
    sections: [
      {
        id: "destination",
        title: "Destination",
        desc: "Where the trail lives and what to leave out.",
        fields: [
          channelSelect("log_channel", "Log channel", "THE FLUSSINATOR writes all selected events here."),
          toggle("ignore_bots", "Ignore bots", "Skip events caused by other bots and webhooks."),
          { key: "ignore_channels", label: "Ignored channels", desc: "Messages in these channels won't appear in the log.", type: "multi", source: "text-channels" },
        ],
      },
      {
        id: "events",
        title: "Events to log",
        desc: "Pick the signal you want. Less is often more.",
        fields: [
          toggle("log_messages", "Message edits & deletes", "Cached message content, author and channel."),
          toggle("log_members", "Member joins & leaves", "Account age, avatar and member count."),
          toggle("log_moderation", "Bans & timeouts", "Server bans, unbans and timeout changes."),
          toggle("log_roles", "Role changes", "Roles added to or removed from members."),
          toggle("log_voice", "Voice activity", "Joins, leaves and moves between voice channels."),
          toggle("log_server", "Server structure", "Channel and role creation or deletion."),
        ],
      },
    ],
  },

  roles: {
    id: "roles",
    name: "Roles & Reaction Roles",
    short: "Let members choose their own roles with reactions.",
    description: "A tidy role menu that lets members opt into pings, hobbies and community roles without moderator help.",
    group: "Engagement",
    icon: "badge",
    tone: "violet",
    triggers: "Reaction added · reaction removed",
    commands: ["/role add", "/role remove", "/role list"],
    permissions: ["Manage Roles"],
    tip: "THE FLUSSINATOR can only assign roles that sit below its own highest role. Reaction rules are tied to a message ID, so they survive restarts.",
    sections: [
      {
        id: "reactions",
        title: "Reaction roles",
        desc: "Each rule links an emoji on a message to a role.",
        fields: [
          {
            key: "reaction_roles",
            type: "list",
            label: "Role menu rules",
            desc: "Post your role message first, then paste its message ID here.",
            add_label: "Add reaction role",
            max: 15,
            item_title: (item) => `${item.emoji || "✨"} ${item.label || "Reaction role"}`,
            new_item: (ctx) => ({
              channel_id: ctx.defaultTextChannel || "",
              message_id: "",
              emoji: "✨",
              role_id: ctx.defaultRole || "",
              label: "New role",
              description: "",
            }),
            fields: [
              { key: "emoji", label: "Emoji", type: "text", placeholder: "🎮", maxlength: 64, half: true },
              { key: "label", label: "Label", type: "text", placeholder: "Gamer", maxlength: 80, half: true },
              { ...roleSelect("role_id", "Role", ""), half: true },
              { ...channelSelect("channel_id", "Channel", ""), half: true },
              { key: "message_id", label: "Message ID", type: "text", placeholder: "1180246987426504704", maxlength: 64 },
              { key: "description", label: "Short description", type: "text", placeholder: "Optional context for the role", maxlength: 120 },
            ],
          },
        ],
      },
      {
        id: "behavior",
        title: "Behavior",
        desc: "Control what happens when members react.",
        fields: [
          {
            key: "reaction_mode",
            label: "Reaction mode",
            desc: "How THE FLUSSINATOR handles a second reaction from the same member.",
            type: "select",
            options: [
              { value: "toggle", label: "Toggle on and off" },
              { value: "add_only", label: "Add only (keep role)" },
              { value: "unique", label: "One role per message" },
            ],
          },
          toggle("dm_on_role", "DM a confirmation", "Send a small note when a member picks up a role."),
        ],
      },
      {
        id: "self-service",
        title: "Self-assignable roles",
        desc: "Roles members can add or remove with /role.",
        fields: [
          { key: "assignable_roles", label: "Self-assignable roles", desc: "Only these roles can be changed with /role add and /role remove.", type: "multi", source: "roles" },
        ],
      },
    ],
  },

  leveling: {
    id: "leveling",
    name: "Leveling",
    short: "Reward conversation with XP, levels and roles.",
    description: "A quiet progression system that celebrates active members without turning chat into a competition.",
    group: "Engagement",
    icon: "trophy",
    tone: "amber",
    triggers: "Messages with XP cooldown",
    commands: ["/rank", "/leaderboard"],
    permissions: ["Manage Roles", "Send Messages"],
    tip: "A 60-second cooldown keeps XP meaningful. Reward roles are checked against THE FLUSSINATOR's role position before they're assigned.",
    sections: [
      {
        id: "rates",
        title: "XP rates",
        desc: "How much progress a message is worth.",
        fields: [
          { key: "xp_min", label: "Minimum XP", type: "number", min: 1, max: 100, half: true },
          { key: "xp_max", label: "Maximum XP", type: "number", min: 1, max: 200, half: true },
          { key: "cooldown_seconds", label: "XP cooldown", desc: "Time between XP awards for the same member.", type: "slider", min: 0, max: 300, step: 15, suffix: "sec" },
          {
            key: "level_curve",
            label: "Level curve",
            desc: "Classic is balanced. Brisk reaches rewards faster. Marathon stretches the climb.",
            type: "select",
            half: true,
            options: [
              { value: "classic", label: "Classic — balanced" },
              { value: "fast", label: "Brisk — 25% faster" },
              { value: "marathon", label: "Marathon — 50% slower" },
            ],
          },
        ],
      },
      {
        id: "announcements",
        title: "Level-up announcements",
        desc: "Where and how progress gets celebrated.",
        fields: [
          {
            key: "announce_mode",
            label: "Announce level-ups",
            type: "select",
            half: true,
            options: [
              { value: "channel", label: "In a channel" },
              { value: "dm", label: "By direct message" },
              { value: "off", label: "Quietly (no announcement)" },
            ],
          },
          channelSelect("announce_channel", "Announcement channel", "Used when announcements are set to a channel."),
          {
            key: "level_up_message",
            label: "Announcement message",
            desc: "Placeholders: {user}, {username}, {server}, {level}, {member_count}.",
            type: "textarea",
            rows: 3,
            maxlength: 2000,
          },
        ],
      },
      {
        id: "rewards",
        title: "Level rewards",
        desc: "Hand out roles automatically as members climb.",
        fields: [
          {
            key: "level_roles",
            type: "list",
            label: "Reward ladder",
            desc: "Roles are granted when a member reaches the level.",
            add_label: "Add reward",
            max: 30,
            item_title: (item) => `Level ${item.level || "?"} → ${item.role_id ? "role reward" : "choose a role"}`,
            new_item: (ctx) => ({ level: 5, role_id: ctx.defaultRole || "" }),
            fields: [
              { key: "level", label: "Level", type: "number", min: 1, max: 500, half: true },
              { ...roleSelect("role_id", "Role", ""), half: true },
            ],
          },
          toggle("stack_rewards", "Keep every reward role", "When off, THE FLUSSINATOR keeps only the highest reward the member has earned."),
        ],
      },
      {
        id: "scope",
        title: "Where XP counts",
        desc: "Keep bot channels and staff chatter out of the leaderboard.",
        fields: [
          { key: "ignored_channels", label: "Ignored channels", desc: "No XP is awarded in these channels.", type: "multi", source: "text-channels" },
          { key: "ignored_roles", label: "Ignored roles", desc: "Members with these roles don't earn XP.", type: "multi", source: "roles" },
        ],
      },
    ],
  },

  tickets: {
    id: "tickets",
    name: "Tickets",
    short: "Private support channels in one click.",
    description: "A friendly support panel that opens a private channel, pings your team and keeps a clean record of every conversation.",
    group: "Support",
    icon: "ticket",
    tone: "teal",
    triggers: "Panel button click",
    commands: ["/ticket-panel"],
    permissions: ["Manage Channels", "Manage Roles", "Send Messages"],
    tip: "The support role can see every ticket. The opener and your team are the only people with access to the channel.",
    previewAction: { action: "post-ticket-panel", label: "Post panel", icon: "send" },
    sections: [
      {
        id: "panel",
        title: "Support panel",
        desc: "The invitation members see before opening a ticket.",
        fields: [
          channelSelect("panel_channel", "Panel channel", "Where the support panel is posted."),
          { key: "panel_title", label: "Panel title", type: "text", maxlength: 256, placeholder: "Need a hand?" },
          { key: "panel_message", label: "Panel message", type: "textarea", rows: 3, maxlength: 2000 },
          { key: "panel_color", label: "Panel colour", type: "color", half: true },
          { key: "button_label", label: "Button label", type: "text", maxlength: 80, half: true },
        ],
      },
      {
        id: "routing",
        title: "Routing & limits",
        desc: "Where tickets live and who can help.",
        fields: [
          { ...channelSelect("category_id", "Ticket category", "New ticket channels are created here.", { category: true }), half: true },
          channelSelect("log_channel", "Ticket log", "Opened and closed events are written here."),
          { key: "support_roles", label: "Support roles", desc: "These roles can view, reply to and close tickets.", type: "multi", source: "roles" },
          { key: "max_open_per_user", label: "Open tickets per member", type: "number", min: 1, max: 5, half: true },
          toggle("ping_support", "Ping support roles", "Mention the support roles when a new ticket opens."),
          toggle("allow_user_close", "Let members close their own tickets", "The opener can close a ticket from the close button."),
        ],
      },
    ],
  },

  temp_voice: {
    id: "temp_voice",
    name: "Temp Voice",
    short: "Join to create a private voice room.",
    description: "Give members their own voice room on demand. Rooms disappear automatically when the last person leaves.",
    group: "Support",
    icon: "audio",
    tone: "violet",
    triggers: "Voice channel join · leave",
    commands: ["No commands needed"],
    permissions: ["Manage Channels", "Move Members"],
    tip: "The room owner can rename, lock and manage their room. Put the hub channel somewhere visible so new members can find it.",
    sections: [
      {
        id: "hub",
        title: "The voice hub",
        desc: "The doorway members join to make a room.",
        fields: [
          { ...channelSelect("hub_channel_id", "Hub channel", "Members join this channel to spawn a room.", { voice: true }), half: true },
          { ...channelSelect("category_id", "Room category", "Temporary channels are created under this category.", { category: true }), half: true },
          { key: "name_template", label: "Room name template", desc: "Use {username} for the member's display name.", type: "text", maxlength: 100, placeholder: "🔊 {username}'s lounge" },
        ],
      },
      {
        id: "defaults",
        title: "Room defaults",
        desc: "How each new room starts out.",
        fields: [
          { key: "user_limit", label: "User limit", desc: "0 means unlimited.", type: "slider", min: 0, max: 25, step: 1, suffix: "members" },
          {
            key: "bitrate_kbps",
            label: "Bitrate",
            type: "select",
            half: true,
            options: [
              { value: 64, label: "64 kbps" },
              { value: 96, label: "96 kbps" },
              { value: 128, label: "128 kbps" },
              { value: 256, label: "256 kbps" },
            ],
          },
          toggle("delete_when_empty", "Delete empty rooms", "Remove the temporary channel as soon as everyone leaves."),
          { key: "allowed_role_ids", label: "Who can create rooms", desc: "Leave empty to let everyone use the hub. Otherwise only these roles can create a room.", type: "multi", source: "roles" },
        ],
      },
    ],
  },

  custom_commands: {
    id: "custom_commands",
    name: "Custom Commands",
    short: "Your server's inside jokes, links and lore.",
    description: "Small prefix commands for the things you explain over and over: rules, socials, roles, or a fresh virtual coffee.",
    group: "Engagement",
    icon: "terminal",
    tone: "teal",
    triggers: "Prefix message",
    commands: ["!rules", "!socials", "!coffee"],
    permissions: ["Send Messages", "Manage Messages"],
    tip: "Commands use the global prefix from Utility & Info. Keep responses short and useful; embed responses are best for links and rules.",
    sections: [
      {
        id: "commands",
        title: "Commands",
        desc: "Each entry becomes a prefix command.",
        fields: [
          {
            key: "commands",
            type: "list",
            label: "Custom commands",
            desc: "Placeholders: {user}, {username}, {server}, {member_count}.",
            add_label: "Add command",
            max: 40,
            item_title: (item) => `!${item.name || "new-command"}`,
            new_item: () => ({ name: "newcommand", description: "", response: "Hello from {server}!", embed: true }),
            fields: [
              { key: "name", label: "Command name", type: "text", maxlength: 32, half: true, placeholder: "rules" },
              { key: "description", label: "Internal note", type: "text", maxlength: 100, half: true, placeholder: "What this command is for" },
              { key: "response", label: "Response", type: "textarea", rows: 3, maxlength: 1500 },
              toggle("embed", "Send as an embed", "Useful for links, rules and longer answers."),
            ],
          },
        ],
      },
      {
        id: "behavior",
        title: "Behavior",
        desc: "Small finishing touches.",
        fields: [
          toggle("delete_trigger", "Delete the trigger message", "Remove the member's !command message after THE FLUSSINATOR replies."),
        ],
      },
    ],
  },

  embeds: {
    id: "embeds",
    name: "Embeds",
    short: "A polished embed composer for your team.",
    description: "Give trusted members a no-code way to post announcements, event details and community updates that match your brand.",
    group: "Engagement",
    icon: "layout",
    tone: "blue",
    triggers: "Slash command",
    commands: ["/embed"],
    permissions: ["Embed Links", "Mention Everyone (optional)"],
    tip: "The studio on this page is a live preview. Send a test to check the destination and colour before handing access to your team.",
    previewAction: { action: "send-test-embed", label: "Send test", icon: "send" },
    sections: [
      {
        id: "defaults",
        title: "Embed defaults",
        desc: "Starting points for every new embed.",
        fields: [
          channelSelect("destination_channel", "Test destination", "The dashboard's test embed is posted here."),
          { key: "default_color", label: "Default colour", type: "color", half: true },
          { key: "default_footer", label: "Default footer", type: "text", maxlength: 256, half: true },
          toggle("allow_everyone", "Allow @everyone and @here", "Only enable this if you trust everyone with embed access."),
          { key: "allowed_roles", label: "Roles that can use /embed", desc: "Administrators can always use it. If empty, Manage Messages is required.", type: "multi", source: "roles" },
        ],
      },
    ],
  },

  utility: {
    id: "utility",
    name: "Utility & Info",
    short: "The small commands members reach for every day.",
    description: "Help, ping, server info and member info. The quiet utility belt that makes THE FLUSSINATOR feel finished.",
    group: "Core",
    icon: "wrench",
    tone: "slate",
    triggers: "Slash + prefix commands",
    commands: ["/help", "/ping", "/botinfo", "/serverinfo", "/userinfo", "/avatar"],
    permissions: ["Send Messages", "Embed Links"],
    tip: "Ephemeral responses keep bot commands out of busy channels. Prefix commands and slash commands share the same settings.",
    sections: [
      {
        id: "behavior",
        title: "Command behavior",
        desc: "How THE FLUSSINATOR responds to everyday commands.",
        fields: [
          { key: "prefix", label: "Command prefix", desc: "1-3 characters, no spaces. Slash commands are always available.", type: "text", maxlength: 3, half: true, placeholder: "!" },
          toggle("ephemeral_responses", "Use ephemeral replies", "Only the person who ran the command sees the response (slash commands)."),
          toggle("delete_invocation", "Delete prefix command messages", "Keep channels tidy by removing the invoking message."),
          toggle("dm_help", "DM the help guide", "Send /help to the member's DMs instead of the channel."),
        ],
      },
    ],
  },

  ai_chat: {
    id: "ai_chat",
    name: "AI Chat",
    short: "A resident AI with a personality, memory and actual opinions.",
    description: "Give your server an AI that talks like a regular — dry, lowercase, honest and independent-minded — with short-term context and member-controlled long-term memory.",
    group: "Intelligence",
    icon: "sparkles",
    tone: "teal",
    triggers: "Mentions · replies · auto-chat · learned auto-generation",
    commands: [
      "/ask",
      "/memory view",
      "/memory forget",
      "/ai lock",
      "/ai unlock",
      "/ai status",
      "/generate status",
      "/generate message",
      "/generate dialogue",
      "/generate butthurts",
      "/generate wipe",
      "/generate delete",
      "/ignore-me",
      "/unignore-me",
    ],
    permissions: ["Read Message History", "Send Messages"],
    tip: "Learned reading is opt-in per channel and off by default. Stored messages expire after 30 days, members can run /ignore-me to opt out, and channel locks mute both replies and generation. Use the generation card below to preview or wipe the corpus.",
    previewAction: { action: "test-ai-chat", label: "Test reply", icon: "play" },
    sections: [
      {
        id: "presence",
        title: "Where it lives",
        desc: "Pick the channels, how it joins in, and how it learns the room's pace.",
        fields: [
          {
            key: "channels",
            label: "Channels",
            desc: "THE FLUSSINATOR only listens in these channels. Leave empty to allow every text channel. Channels can also be locked in Discord with !ai lock #channel.",
            type: "multi",
            source: "text-channels",
          },
          {
            key: "respond_mode",
            label: "Reply mode",
            desc: "Mentions only stays quiet until called. Auto-chat replies to mentions and occasionally joins rolling conversations at a learned, rate-limited pace.",
            type: "select",
            half: true,
            options: [
              { value: "mentions", label: "Only when mentioned or replied to" },
              { value: "channel", label: "Auto chat in these channels" },
            ],
          },
          { key: "cooldown_seconds", label: "/ask cooldown", desc: "Minimum seconds between /ask commands from the same member. Direct replies and mentions always answer.", type: "number", min: 0, max: 120, suffix: "sec", half: true },
          { key: "ambient_share_percent", label: "Auto-chat participation", desc: "Rough share of a busy channel's messages it joins. Real activity, quiet hours and hard caps keep it from spamming.", type: "number", min: 2, max: 20, suffix: "%", half: true },
          toggle("typing_indicator", "Show typing indicator", "Let the channel see that THE FLUSSINATOR is thinking while it composes a reply."),
        ],
      },
      {
        id: "persona",
        title: "Personality",
        desc: "The permanent eccentric character brief and any extra notes from the owner. Edits save to the workspace and shape optional AI polish and memory extraction. Live replies come from the GenAi generator service and the channel's learned corpus.",
        fields: [
          { key: "creator_name", label: "Creator name", desc: "Used in the system prompt as the person who built THE FLUSSINATOR.", type: "text", maxlength: 80, half: true, placeholder: "Alex" },
          { key: "model", label: "Model", desc: "Any chat-completions model your provider exposes.", type: "text", maxlength: 80, half: true, placeholder: "gpt-4o-mini" },
          {
            key: "system_prompt",
            label: "Personality brief",
            desc: "The permanent foundation. Placeholders: {creator}, {server}, {author}. Tone notes and memory are layered on automatically.",
            type: "textarea",
            rows: 10,
            maxlength: 8000,
          },
          {
            key: "extra_instructions",
            label: "Extra instructions",
            desc: "Optional server-specific rules appended to the brief. Leave empty to use only the foundation.",
            type: "textarea",
            rows: 3,
            maxlength: 2000,
            placeholder: "Optional extra notes for the AI…",
          },
        ],
      },
      {
        id: "memory",
        title: "Memory & tone",
        desc: "Short-term context and durable notes, with limits you control.",
        fields: [
          toggle("memory_enabled", "Long-term memory", "Remember durable preferences, hobbies and running jokes between conversations."),
          { key: "memory_retention_days", label: "Retention", desc: "Notes older than this are wiped automatically.", type: "number", min: 1, max: 365, suffix: "days", half: true },
          { key: "history_turns", label: "Short-term context", desc: "Recent messages kept in RAM per channel. Cleared on restart.", type: "number", min: 2, max: 40, suffix: "messages", half: true },
          toggle("adapt_tone", "Adapt to the room", "Detect serious, playful, argumentative or casual tones and nudge the reply style."),
        ],
      },
      {
        id: "model",
        title: "Model settings",
        desc: "How loose and long the replies should be.",
        fields: [
          { key: "temperature", label: "Temperature", desc: "Lower is steadier, higher is more unhinged. 0.85 keeps the wit without the chaos.", type: "slider", min: 0, max: 2, step: 0.05, half: true },
          { key: "max_tokens", label: "Reply length cap", desc: "Maximum tokens per answer. Around 220 keeps replies casual.", type: "number", min: 60, max: 500, suffix: "tokens", half: true },
        ],
      },
      {
        id: "reading",
        title: "Opt-in reading",
        desc: "GenAI-style learning from real member messages. Nothing is read until you opt a channel in.",
        fields: [
          toggle("read_messages", "Read opted-in channels", "Store messages from the channels below so THE FLUSSINATOR can learn the room's real voice. Off by default."),
          {
            key: "read_channels",
            label: "Opt-in read channels",
            desc: "Only these channels are read for learning. Leave empty to read nothing. Channel locks and members who run /ignore-me are always skipped.",
            type: "multi",
            source: "text-channels",
          },
          {
            key: "read_filter_words",
            label: "Filtered words & phrases",
            desc: "Press Enter or comma after each entry. Matching messages are never stored.",
            type: "words",
            placeholder: "Type a word or phrase and press Enter",
          },
          toggle("read_ignore_links", "Skip messages with links", "Links and Discord invites are not stored as learning material."),
          toggle("read_ignore_commands", "Skip bot prefix commands", "Ignore messages that start with the bot's prefix."),
          toggle("read_ignore_mentions", "Skip messages with mentions", "Ignore messages that mention members."),
          { key: "corpus_retention_days", label: "Learned message retention", desc: "Stored messages older than this are deleted automatically. GenAI uses 30 days.", type: "number", min: 1, max: 90, suffix: "days", half: true },
        ],
      },
      {
        id: "generation",
        title: "Learned auto-generation",
        desc: "Post Markov-style messages built from real server messages — regular lines, member dialogues and b*tthurts.",
        fields: [
          toggle("auto_generate_enabled", "Auto-generate learned messages", "After enough opted-in messages, occasionally post a learned message in that channel. A 45-second minimum gap keeps it from spamming."),
          { key: "auto_generate_interval", label: "Max generation interval", desc: "With randomization on, each post waits a random 5 to N eligible messages in that channel (default 5-25). With randomization off, it posts every N messages.", type: "number", min: 5, max: 500, suffix: "messages", half: true },
          toggle("auto_generate_randomize", "Randomize the interval", "Pick a fresh threshold each time (between 5 and the max interval) so the rhythm isn't robotic."),
          {
            key: "auto_generate_backend",
            label: "Generator",
            desc: "The self-hosted GenAi generator service supplies the default voice and learned messages. Direct mentions, replies, /ask, ambient chat and learned posts all come from the GenAi service and the channel's learned corpus. Falls back to local Markov when the service is unreachable. Child-safety filtering blocks any child or minor-related output, including slang, euphemisms and obfuscated variants.",
            type: "select",
            half: true,
            options: [
              { value: "markov", label: "GenAi generator service (local Markov, default)" },
              { value: "hybrid", label: "GenAi + AI polish" },
              { value: "ai", label: "AI from learned samples" },
            ],
          },
          {
            key: "locale",
            label: "Response language",
            desc: "Localization hook for learned-generation status messages.",
            type: "select",
            half: true,
            options: [{ value: "en", label: "English" }],
          },
          toggle("strip_mentions", "Strip mentions from output", "Remove pings from generated messages before posting."),
          toggle("strip_links", "Strip links from output", "Remove links and invites from generated messages before posting."),
        ],
      },
    ],
  },
};

export const ACTIVITY_FILTERS = [
  { id: "all", label: "All activity", types: [] },
  { id: "protection", label: "Protection", types: ["moderation", "automod", "system"] },
  { id: "engagement", label: "Engagement", types: ["welcome", "leveling", "role", "custom_command", "embed"] },
  { id: "intelligence", label: "Intelligence", types: ["ai_chat"] },
  { id: "support", label: "Support", types: ["ticket", "temp_voice"] },
  { id: "system", label: "System", types: ["system"] },
];

export const ACTIVITY_META = {
  moderation: { icon: "shield", tone: "rose", label: "Moderation" },
  automod: { icon: "sparkles", tone: "amber", label: "AutoMod" },
  welcome: { icon: "hand", tone: "lime", label: "Welcome" },
  leveling: { icon: "trophy", tone: "amber", label: "Leveling" },
  ticket: { icon: "ticket", tone: "teal", label: "Tickets" },
  temp_voice: { icon: "audio", tone: "violet", label: "Temp Voice" },
  role: { icon: "badge", tone: "violet", label: "Roles" },
  custom_command: { icon: "terminal", tone: "teal", label: "Custom Commands" },
  embed: { icon: "layout", tone: "blue", label: "Embeds" },
  ai_chat: { icon: "sparkles", tone: "teal", label: "AI Chat" },
  system: { icon: "pulse", tone: "slate", label: "System" },
};

export const TONES = {
  lime: { class: "lime", label: "Lime" },
  teal: { class: "teal", label: "Teal" },
  blue: { class: "blue", label: "Blue" },
  amber: { class: "amber", label: "Amber" },
  rose: { class: "rose", label: "Rose" },
  violet: { class: "violet", label: "Violet" },
  slate: { class: "slate", label: "Slate" },
};

export function labelize(value) {
  if (!value) return "—";
  return String(value)
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export function moduleList() {
  return MODULE_GROUPS.flatMap((group) => group.modules.map((id) => MODULES[id]));
}

---
sessionId: session-260707-174343-1uyr
---

# Requirements

### Overview & Goals
The goal is to automate the prestige system so that it acts as a deterrent and automatic defense against spam and compromised accounts. Currently, the `/prestigiodown` command is manual; this plan integrates it with the `AutoMod` system.

### Scope
- **In Scope**:
  - Automatic prestige reduction (-1.0) when AutoMod deletes a message.
  - New "Intelligent" AutoMod filters: Duplicate Content Detection (cross-channel) and Message Burst Detection.
  - Refactoring prestige logic into a shared service.
  - Automatic banning when prestige reaches -10.0.
- **Out of Scope**:
  - Changing how manual prestige commands work (except for internal refactoring).
  - Adding AI-based content analysis (e.g., GPT) for spam detection.

### Functional Requirements
- **Automatic Penalty**: Every time a user's message is deleted by AutoMod (due to high risk score), their prestige must decrease by 1.0 point.
- **Duplicate Detection**: Detect when a user sends the same message (or very similar) to multiple channels within a 2-minute window.
- **Burst Detection**: Detect when a user sends more than 5 messages in less than 10 seconds.
- **Auto-Ban**: If a user's prestige drops to -10.0 or lower, they must be automatically banned from the server.
- **Logging**: The moderation logs should clearly state that a user lost prestige due to AutoMod detection.

# Technical Design

### Current Implementation
- `AutoModService`: Analyzes messages based on static rules (URLs, scam words, account age) and returns a score.
- `Moderation Cog`: Listens to `on_message`, calls `AutoModService`, and deletes messages if the score is high.
- `PrestigeCog`: Manages points and the `/prestigiodown` command, but its logic is self-contained.

### Key Decisions
- **Service-Based Architecture**: Move prestige logic to `PrestigeService` to allow the `Moderation` cog to penalize users without depending on the `PrestigeCog` UI.
- **In-Memory Tracking**: Use a thread-safe dictionary (or simple dict since we are in `asyncio`) to track recent message history for duplicate and burst detection. This avoids database overhead for every message.
- **Fixed Penalty**: Apply a consistent -1.0 penalty per deleted message to ensure the "10 strikes and you are out" rule is clear and predictable.

### Proposed Changes

#### 1. `PrestigeService` (New)
- `add_prestige(guild_id, user_id, amount, reason, bot)`: Updates points and executes `guild.ban()` if threshold reached.
- `get_prestige(guild_id, user_id)`: Retrieves current points.

#### 2. `AutoModService` Enhancement
- Add `USER_HISTORY = {}` to store `{user_id: deque([(timestamp, content_hash, channel_id)])}`.
- New rules:
  - `DuplicateContent`: +45 score (triggers immediate deletion).
  - `MessageBurst`: +25 score (triggers warning, leads to deletion if combined with other factors).

#### 3. `Moderation` Cog Integration
- In `on_message`, after `message.delete()` is called by AutoMod:
  ```python
  await PrestigeService.add_prestige(
      message.guild.id, 
      message.author.id, 
      -1.0, 
      "AutoMod: Spam/Scam detectado", 
      self.bot
  )
  ```

### File Structure
- `proyecto-luna/services/prestige_service.py`: **New**
- `proyecto-luna/services/automod_service.py`: **Modified**
- `proyecto-luna/cogs/moderation.py`: **Modified**
- `proyecto-luna/cogs/prestige.py`: **Modified**
- `proyecto-luna/database.py`: **Modified**

### Architecture Diagram
```mermaid
graph TD
    M[Message Received] --> AM[AutoModService]
    AM -->|Analyze| H[Message History Tracking]
    H -->|Calculate Score| SC[Risk Score]
    SC -->|Score >= 41| MOD[Moderation Cog]
    MOD -->|Delete Message| PS[PrestigeService]
    PS -->|Subtract 1.0| DB[(Database)]
    PS -->|Prestige <= -10| BAN[Automatic Ban]
    MOD -->|Log Action| LOG[Moderation Logs]
```

# Delivery Steps

### ✓ Step 1: Refactor Prestige System into a Service
Create a centralized `PrestigeService` to handle point management and automatic bans.
- Create `proyecto-luna/services/prestige_service.py`.
- Move the core logic (getting records, adding points, checking ban threshold) from `PrestigeCog` to this service.
- Update `PrestigeCog` to use the new service for its commands and message rewards.

### ✓ Step 2: Implement Advanced Spam Detection in AutoModService
Enhance the AutoMod with "intelligent" filters to detect duplicate content and message bursts.
- Update `AutoModService` in `proyecto-luna/services/automod_service.py` to include a memory-based message history tracker.
- Implement `_check_duplicate_content` to identify the same message being sent across multiple channels.
- Implement `_check_message_burst` to detect users sending many messages in a short time.
- Integrate these new rules into the `analyze_message` method with appropriate score increments.

### ✓ Step 3: Integrate AutoMod with Prestige Reduction
Link the AutoMod actions with the Prestige system.
- Modify `Moderation.on_message` in `proyecto-luna/cogs/moderation.py` to call `PrestigeService.add_prestige` when a message is deleted by AutoMod.
- Set a fixed reduction of -1.0 points per deleted message.
- Ensure the automatic ban is triggered via the service if prestige hits -10.0.

### * Step 4: Add Database Configuration for New Filters
Add configuration options for the new AutoMod filters.
- Update `GuildConfig` in `proyecto-luna/database.py` to include scores for duplicate content and message bursts.
- Add the corresponding manual migration logic in `init_db()` to ensure existing databases are updated.
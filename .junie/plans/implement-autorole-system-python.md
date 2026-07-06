---
sessionId: session-260706-004256-1rbj
---

# Requirements Balancing

### Overview & Goals
Implement a modular **AutoRole** system for the Discord bot. This feature will automatically assign a pre-configured role to any new member who joins the server. The implementation will follow the existing Python/discord.py architecture but will introduce the requested Service/Repository layers to ensure high modularity and maintainability.

### Scope
- **In Scope**:
  - Slash command `/autorole set role:@Member` for configuration.
  - Slash command `/autorole view` to check the current configuration.
  - Slash command `/autorole disable` to deactivate the feature.
  - Automatic role assignment on member join event (`on_member_join`).
  - Validation of role hierarchy, `@everyone` restrictions, and bot permissions.
  - Multi-server support using the existing SQLite database.
- **Out of Scope**:
  - Support for multiple auto-roles per server (one-to-one mapping only).
  - Integration with external verification systems (handled by other modules).

### Functional Requirements
- **Configuration**: Administrators can select a role using a role picker in the `/autorole set` command.
- **Persistence**: Settings are saved per guild in the `GuildConfig` table.
- **Automation**: The bot listens for new members and assigns the configured role if it exists and the bot has sufficient permissions.
- **Validations**:
  - The `@everyone` role cannot be selected.
  - The role must be below the bot's highest role in the hierarchy.
  - The role must not be managed by a different integration (unless assignable).
  - The bot must have the `Manage Roles` permission.
- **User Feedback**: Specific success and error messages as requested in the task description.

### User Stories
- **As an Admin**, I want to configure an automatic role so that new members immediately gain access to the community areas.
- **As an Admin**, I want to verify which role is currently set for auto-assignment to ensure the configuration is correct.
- **As an Admin**, I want to disable the auto-role system if our onboarding process changes.

# Technical Design

### Current Implementation
The project is built with **Python 3.10+** using `discord.py`. It uses a modular "Cog" system where each feature is a separate file in `cogs/`. Data persistence is handled via **SQLAlchemy** and **SQLite** in `database.py`. The `GuildConfig` model already contains a `role_auto_assign` column, which we will utilize.

### Proposed Architecture
We will introduce a clean separation of concerns as requested:
- **Cog (Controller/View)**: Handles Discord commands and events.
- **Service (Business Logic)**: Contains validations and assignment logic.
- **Repository (Data Access)**: Handles database operations for `GuildConfig`.

### Components
- **`cogs/autorole.py`**: The Discord entry point.
- **`services/autorole_service.py`**: Logic for permission checks and role assignment.
- **`repositories/guild_settings_repository.py`**: Data access layer for guild-specific settings.
- **`database.py`**: Existing models, extended with `created_at`/`updated_at` for `GuildConfig`.

### Architecture Diagram
```mermaid
graph LR
    Discord[Discord Client] -- on_member_join --> Cog[AutoRoleCog]
    Discord -- /autorole commands --> Cog
    Cog --> Service[AutoRoleService]
    Service --> Repo[GuildSettingsRepo]
    Repo --> DB[(SQLite / GuildConfig)]
    
    subgraph Logic Layer
        Service
    end
    
    subgraph Data Layer
        Repo
        DB
    end
```

### Key Decisions
- **Reuse `role_auto_assign`**: The existing `GuildConfig` already has this column, so we will use it to maintain compatibility with existing admin commands like `/config show`.
- **Cog Listener**: The `on_member_join` listener will be placed in the `AutoRole` cog to keep the module self-contained, rather than adding it to `welcome.py`.
- **Validation in Service**: All logic regarding hierarchy and permissions will reside in the Service layer, making it easier to test and reuse.

### File Structure
```text
proyecto-luna/
├── cogs/
│   └── autorole.py            # Commands and Event Listener
├── repositories/
│   └── guild_settings_repository.py  # DB abstraction
├── services/
│   └── autorole_service.py     # Business logic & validations
├── database.py                 # Updated models & init_db
├── config.py                   # Updated MODULE_EXTENSIONS
└── modules.json                # Enabled module config
```

# Testing Plan

### Validation Approach
Verification will be performed by simulating member joins and command executions in a test server.

### Key Scenarios
1. **Successful Configuration**:
   - Execute `/autorole set role:@Member`.
   - Verify success message: `✅ El AutoRol se ha configurado correctamente.`.
   - Verify DB update.
2. **Automatic Assignment**:
   - New member joins the server.
   - Verify the bot assigns the role immediately.
   - Verify no errors in logs.
3. **Disabling the System**:
   - Execute `/autorole disable`.
   - Verify success message: `✅ El AutoRol ha sido desactivado.`.
   - Join with a new member and verify no role is assigned.

### Edge Cases
- **Hierarchy Violation**: Try to set a role higher than the bot's top role. Expected: Error message indicating hierarchy issue.
- **Permission Loss**: Remove the bot's `Manage Roles` permission and join with a new member. Expected: Graceful error handling in logs.
- **Deleted Role**: Set an auto-role, delete the role from Discord, then join with a new member. Expected: Service detects the role is missing and logs the issue.
- **@everyone**: Attempt to set `@everyone` as the auto-role. Expected: Validation error.

# Delivery Steps

### ✓ Step 1: Database Schema & Migrations
Update the `GuildConfig` model in `proyecto-luna/database.py` and the `init_db()` migration logic.
- Add `created_at` and `updated_at` columns to `GuildConfig` (using `DateTime` with `default=datetime.utcnow`).
- Ensure `role_auto_assign` column is properly handled in `init_db()` for existing databases.
- Follow the existing SQLAlchemy pattern and `ALTER TABLE` migration style found in the project.

### ✓ Step 2: Implement GuildSettingsRepository
Create a new repository to handle data access for guild settings.
- Create `proyecto-luna/repositories/guild_settings_repository.py`.
- Implement methods: `get_config(guild_id)`, `update_role(guild_id, role_id)`, `remove_role(guild_id)`.
- Use the existing `SessionLocal` and `GuildConfig` model from `database.py`.

### ✓ Step 3: Implement AutoRoleService with Logic & Validations
Create a service to encapsulate the business logic for AutoRole.
- Create `proyecto-luna/services/autorole_service.py`.
- Implement `assign_role_to_member(member)`: Logic for the join event.
- Implement `set_auto_role(guild, role)`: Logic for setting the role with validations (hierarchy, @everyone, managed roles).
- Implement `get_auto_role(guild)`: For viewing current config.
- Implement `disable_auto_role(guild)`: For removing the config.
- Include bot permission checks (`manage_roles`).

### ✓ Step 4: Create AutoRole Cog (Commands & Events)
Create the Discord interface for the AutoRole system.
- Create `proyecto-luna/cogs/autorole.py`.
- Implement slash commands: `/autorole set [role]`, `/autorole view`, `/autorole disable`.
- Implement `@commands.Cog.listener()` for `on_member_join` that calls the service.
- Use `app_commands.Group` for the command structure.
- Ensure only users with `Administrator` permission can use the commands.
- Implement the specific success/error messages requested by the user.

### ✓ Step 5: Module Integration & Registration
Enable the new module in the bot's configuration.
- Add `"autorole": "cogs.autorole"` to `MODULE_EXTENSIONS` in `proyecto-luna/config.py`.
- Update `modules.json` to include the `autorole` module (initially `enabled: true`).
- Verify that `main.py` correctly loads the new extension on startup.
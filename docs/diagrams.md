# Diagrams

These diagrams capture the conceptual design. See [Architecture](architecture.md) for the implemented module and table names. One synchronous worker runs the polling, dispatch and retention steps.

## Component architecture

### Phase 2 credential lifecycle

```mermaid
flowchart TD
    Gate{Manual monitoring on?}
    Gate -->|No| Idle[No Tesla requests or token renewal]
    Gate -->|Yes| Load[Load saved rotations or bootstrap from private env]
    Load --> Due{Access expires within 60 seconds?}
    Due -->|Yes| Renew[Tesla refresh grant]
    Due -->|No| Read[Read vehicle data]
    Renew -->|Both replacement tokens| Save[Atomically save private token file]
    Save --> Read
    Read -->|First HTTP 401| RenewOnce[Refresh and retry vehicle once]
    RenewOnce -->|Accepted| Fresh[Process observed state]
    Read -->|Accepted| Fresh
    Renew -->|Rejected or unavailable| Failure[Record authentication incident in SQLite]
    Save -->|Write failure| Failure
    RenewOnce -->|Still rejected or unavailable| Failure
    Load -->|Damaged storage| Failure
    Failure --> Status[Show auth failure in status; keep open journey]
    Failure --> Warning[Incident warning and at most one login escalation follow-up]
    Warning -->|Telegram unavailable| Retry[Retry delivery even after monitoring off]
```

Vehicle data and tokens are never fabricated during failure. An authenticated
vehicle response clears an authentication incident; stale/missing drive data
still uses the separate telemetry-outage policy. See
[ADR-0005](decisions/0005-tesla-token-lifecycle.md) for crash and storage limits.

### Phase 1 mock components

```mermaid
flowchart LR
    User[Authorised Telegram user]
    TG[Telegram Bot API]

    subgraph Service[Python 3.12 service - one process]
        Poller[Telegram poller and handler]
        Auth[User and chat authorizer]
        Mock[Mock journey source]
        Normalizer[Telemetry normalizer and freshness policy]
        Monitor[Monitoring service]
        SM[Transition detector]
        Mode[Mode and recording policy]
        Drives[Drive tracker]
        Dispatcher[Alert dispatcher]
        Retention[Retention service]
        Client[Telegram client]
        Clock[UTC clock and London formatter]
        Store[SQLite store and migrations]
    end

    DB[(Persistent SQLite volume)]

    User -->|command or callback| TG
    TG -->|outbound long polling response| Poller
    Poller --> Auth
    Auth -->|authorised mock/mode/recording command| Mock
    Auth -->|authorised policy change or acknowledgement| Store
    Mock -->|synthetic telemetry sample| Normalizer
    Normalizer -->|typed sample; stale becomes UNKNOWN| Monitor
    Monitor --> SM
    Monitor --> Mode
    Monitor --> Drives
    Mode -->|read persisted policy| Store
    Drives -->|atomic state, drive, route and Loan alert write| Store
    Store <--> DB
    Dispatcher -->|read due; record result| Store
    Retention -->|purge eligible completed history| Store
    Clock --> Monitor
    Clock --> Dispatcher
    Dispatcher --> Client
    Client -->|HTTPS send/edit/answer| TG
    TG -->|alert and button| User
```

No inbound port is exposed. All Telegram traffic is initiated outbound by the
service. A future Fleet Telemetry adapter would enter at the normalizer boundary
and is not part of Phase 1.

## Observation, recording-policy, and notification sequence

```mermaid
sequenceDiagram
    autonumber
    actor U as Authorised user
    participant T as Telegram API
    participant H as Update handler
    participant M as Mock journey source
    participant N as Telemetry normalizer
    participant S as Monitoring service
    participant P as Recording policy
    participant D as SQLite store
    participant A as Alert dispatcher

    U->>T: /mock DRIVING
    T-->>H: update via getUpdates
    H->>H: verify user ID and chat ID
    H->>M: submit synthetic DRIVING sample
    M->>N: sample(event ID, UTC, optional telemetry)
    N->>N: validate; stale becomes UNKNOWN<br/>missing values remain unavailable
    N->>S: typed TelemetrySample
    S->>P: read mode and personal-recording preference
    P-->>S: recording, notification, and route policies
    S->>D: process sample and policy atomically

    alt NORMAL and personal recording OFF
        Note over D: deduplicate event<br/>update minimal state only<br/>discard journey telemetry<br/>no drive and no alert
    else NORMAL and personal recording ON
        Note over D: update state<br/>start/update/complete drive<br/>notification policy NONE
    else LOAN_MONITORING
        Note over D: update state<br/>start/update/complete drive<br/>policy START_AND_END_WITH_ACK<br/>create start/end alert
        D-->>S: newly created Loan alert
    end

    H->>D: persist next Telegram offset
    H-->>T: send command confirmation

    loop Loan alert initial send and each 60-second reminder
        A->>D: expire old alerts; find due ACTIVE alerts
        D-->>A: due alert
        A->>D: re-check ACTIVE and unexpired
        A->>T: sendMessage(text, Acknowledge button)
        alt Telegram accepts message
            T-->>A: message ID
            A->>D: record success and next_due = now + 60s
            T-->>U: display alert
        else retryable failure
            T-->>A: timeout, 429, or 5xx
            A->>D: record safe error category and bounded backoff
        end
    end
```

## Mode and personal-recording controls

```mermaid
sequenceDiagram
    autonumber
    actor U as Authorised user
    participant T as Telegram API
    participant H as Update handler
    participant Z as Authorizer
    participant D as SQLite store

    U->>T: /mode loan or /recording on
    T-->>H: update via getUpdates
    H->>Z: verify exact user ID and chat ID
    alt not authorised
        Z-->>H: deny
        H->>T: generic denial
    else authorised
        Z-->>H: allow
        H->>D: persist explicit preference and UTC changed time
        D-->>H: resulting mode and recording status
        H->>T: confirmation without private trip data
    end
    H->>D: persist next update offset
```

Policy matrix:

| Operating mode | Personal recording | Store journey | Phase 1 notification policy |
|---|---:|---:|---|
| `NORMAL` | off | no | `NONE` |
| `NORMAL` | on | yes | `NONE` |
| `LOAN_MONITORING` | either | yes | `START_AND_END_WITH_ACK` |

The notification policy is a separate typed decision. Future Normal Mode values
such as `END_ONLY` can be introduced without changing journey persistence.

## Acknowledgement sequence

```mermaid
sequenceDiagram
    autonumber
    actor U as Authorised user
    participant T as Telegram API
    participant H as Update handler
    participant Z as Authorizer
    participant D as SQLite store

    U->>T: click Acknowledge
    T-->>H: callback query ack:v1:alert-uuid
    H->>Z: is_allowed(from.id, message.chat.id)

    alt identity is not authorised
        Z-->>H: deny
        H->>T: answerCallbackQuery("Not authorised")
        Note over H: Do not disclose alert details<br/>or mutate SQLite
    else identity is authorised
        Z-->>H: allow
        H->>H: strictly parse callback version and UUID
        H->>D: acknowledge_alert(alert UUID, UTC time)
        alt alert is ACTIVE
            D-->>H: ACKNOWLEDGED
            H->>T: answer callback and edit clicked message
        else already acknowledged or expired
            D-->>H: terminal status (no mutation)
            H->>T: answer callback with terminal status
        else unknown UUID
            D-->>H: not found
            H->>T: answer callback generically
        end
    end
    H->>D: persist next Telegram offset after terminal handling
```

## Vehicle-state machine

`UNKNOWN` is observable but not a stable motion state. The dashed arrows record
the raw observation without replacing the stable baseline.

```mermaid
stateDiagram-v2
    [*] --> NoBaseline
    NoBaseline --> Parked: first PARKED / baseline only
    NoBaseline --> Driving: first DRIVING / baseline only
    NoBaseline --> NoBaseline: UNKNOWN / record raw state

    Parked --> Driving: DRIVING / emit detected start transition
    Driving --> Parked: PARKED / emit detected end transition

    Parked --> Parked: PARKED / no alert
    Driving --> Driving: DRIVING / no alert
    Parked --> Parked: UNKNOWN / retain PARKED baseline
    Driving --> Driving: UNKNOWN / retain DRIVING baseline
```

Conceptually, `UNKNOWN` is recorded alongside the stable-state machine. It is
shown as a self-transition so the drive baseline remains unambiguous. Whether a
transition becomes a journey or alert is decided by the policy matrix.

## Drive lifecycle state machine

```mermaid
stateDiagram-v2
    [*] --> NoDrive
    NoDrive --> NoDrive: Normal + recording off / discard trip telemetry
    NoDrive --> InProgress: recorded PARKED to DRIVING / store real start fields
    NoDrive --> IncompleteStart: enable recording or Loan while DRIVING / actual start unavailable
    InProgress --> InProgress: enable Loan / preserve start, set activation, end alert only
    InProgress --> InProgress: DRIVING sample / optional real route point
    IncompleteStart --> IncompleteStart: DRIVING sample / optional real route point
    InProgress --> InProgress: UNKNOWN / preserve open drive; fabricate nothing
    IncompleteStart --> IncompleteStart: UNKNOWN / preserve open drive; fabricate nothing
    InProgress --> Completed: observed PARKED / store available end fields
    IncompleteStart --> Completed: observed PARKED / keep start fields unavailable
    Completed --> NoDrive: durable completion
```

An in-progress drive keeps its recording/notification policy across mode changes
and restarts. A Normal recorded drive promoted to Loan keeps its genuine start
but receives no retrospective start alert; its end alert is sent when it
completes. Zero reported distance is a valid completed drive.

## Alert lifecycle state machine

```mermaid
stateDiagram-v2
    [*] --> Active: Loan drive start/end committed
    Active --> Active: send succeeds / next due in 60s
    Active --> Active: send fails / bounded retry
    Active --> Acknowledged: authorised callback
    Active --> Superseded: drive ends while start alert remains active
    Active --> Expired: UTC now >= expires_at
    Acknowledged --> Acknowledged: repeated callback / idempotent response
    Superseded --> Superseded: repeated callback / terminal response
    Expired --> Expired: repeated callback / terminal response
    Acknowledged --> [*]
    Superseded --> [*]
    Expired --> [*]
```

## Persistence relationships

```mermaid
erDiagram
    RUNTIME_PREFERENCES ||--|| VEHICLE_STATE : controls
    PROCESSED_EVENTS }o--|| VEHICLE_STATE : deduplicates
    VEHICLE_STATE ||--o{ VEHICLE_OBSERVATIONS : summarizes
    VEHICLE_OBSERVATIONS ||--o| DRIVES : may_start
    DRIVES ||--o{ DRIVE_ROUTE_POINTS : contains
    DRIVES ||--o{ ALERTS : may_create
    ALERTS ||--o{ DELIVERY_ATTEMPTS : has

    RUNTIME_PREFERENCES {
        int singleton_id PK
        text operating_mode
        boolean personal_recording
        datetime changed_at
    }
    PROCESSED_EVENTS {
        text source_event_id PK
        datetime processed_at
    }
    VEHICLE_STATE {
        int singleton_id PK
        text last_observed_state
        datetime last_observed_at
        text last_stable_state
        datetime last_stable_at
    }
    VEHICLE_OBSERVATIONS {
        int id PK
        text source_event_id UK
        text state
        datetime observed_at
        real latitude_nullable
        real longitude_nullable
        real odometer_nullable
        real battery_nullable
    }
    DRIVES {
        uuid id PK
        int start_observation_id UK
        int end_observation_id UK
        text status
        text captured_mode
        text notification_policy
        boolean incomplete_start
        datetime started_at_nullable
        datetime monitoring_started_at
        datetime loan_monitoring_started_at_nullable
        datetime ended_at_nullable
        int duration_seconds_nullable
        real distance_nullable
    }
    DRIVE_ROUTE_POINTS {
        int id PK
        uuid drive_id FK
        int observation_id UK
        datetime observed_at
        real latitude
        real longitude
    }
    ALERTS {
        uuid id PK
        uuid drive_id FK
        text alert_type
        text status
        datetime created_at
        datetime expires_at
        datetime next_due_at
        datetime acknowledged_at
        datetime superseded_at
    }
    DELIVERY_ATTEMPTS {
        int id PK
        uuid alert_id FK
        datetime attempted_at
        text outcome
        int telegram_message_id
        text safe_error_category
    }
```

When Normal Mode personal recording is off, optional telemetry and historical
observations are discarded before the persistence boundary. Only bounded event
dedupe metadata and the singleton current vehicle state remain. Observation
rows are used only for an approved recorded journey.

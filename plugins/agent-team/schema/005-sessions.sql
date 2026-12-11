-- Every CLI session a seat starts. A /clear or a restart starts a new one, which the CLI saves as a log of
-- its own, so a seat has one row per log; a resumed session keeps its first row. `transcript` is the file the
-- CLI saves it in, as its SessionStart hook says: on a shared machine the save at a run's end copies only these.
create table sessions (
    team text not null,
    run_id text references runs (id),
    seat text not null,
    session_id text not null,
    transcript text not null default '',
    started timestamptz not null default now(),
    primary key (team, seat, session_id)
);

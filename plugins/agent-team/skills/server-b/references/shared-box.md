# The shared box

Every seat in this group shares one server. One seat's heavy job slows every other seat.

## At the start of a run

The orchestrator measures cores, load, memory and free disk, and logs them with `T log`. The brief
carries each seat's CPU share and the disk floor.

## CPU

- Heavy jobs (renders, builds, test suites, trials) use at most your CPU share: by default a quarter
  of the cores, unless the brief says otherwise. Pass it as the job's worker or thread count.
- Trials and long runs the orchestrator wants go to a LOW seat, never to the orchestrator.

## Disk

- Check free disk against the floor before a build.
- A hold pauses every build on the box. The board has no hold flag yet, so a hold is a message from
  the orchestrator, `hold builds: <why>`, and it lasts until the orchestrator sends
  `builds resume`. While one is in force, don't start a build; no hold message means no hold.
  The orchestrator logs both (`T log orchestrator "hold" "<why>"`) so a seat that joins late can
  check `T logbook`.
- Prune or delete only what the user approved, exactly that scope. Never images, caches or
  folders beyond it, and never another seat's.

## Shared mounts

- Never search a whole shared mount (`find /`, `find <mount>`, `du` of a mount). Search the folder
  your ticket names.
- Leave no caches or uncommitted work in shared roots.

## Network

Two different things, never mixed:

- Task egress: whether a benchmark task's own network is allowed. It is set per task, in the task.
- Your own sandbox: never turned off because of a remark about task egress. If a command you need
  is blocked, block the ticket and say which host; the server setup lists the hosts seats need.

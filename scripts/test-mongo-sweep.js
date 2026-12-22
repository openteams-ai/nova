// The tests' MongoDB only (scripts/test-mongo.sh runs this with mongosh every half minute, IDLE_SECONDS set before it):
// end the sessions whose open transaction has done nothing for that long, left by a test process killed inside one,
// which would otherwise hold its database against a drop for as long as the server lets a transaction live. The idle
// time is $currentOp's timeInactiveMicros, which a step of the machine's wall clock does not move.
db.getSiblingDB("admin").aggregate([
  { $currentOp: { allUsers: true, idleSessions: true } },
  { $match: { type: "idleSession", "transaction.timeInactiveMicros": { $gt: IDLE_SECONDS * 1000000 } } },
]).forEach((op) => db.adminCommand({ killSessions: [{ id: op.lsid.id, uid: op.lsid.uid }] }));

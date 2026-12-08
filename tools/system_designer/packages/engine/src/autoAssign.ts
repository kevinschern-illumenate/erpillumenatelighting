import type { Design, Run } from '@ill/core-schemas/design';
import { checkDesign, type CheckInput } from './designCheck';
import { autoAssignRuns, placeConfiguratorSupplies, placementKey, removeSupply, type PowerContext } from './power';
import { removeCabinet } from './site';

/** What the wire check needs besides the design: the same inputs the Check step runs on. */
export type Wiring = Omit<CheckInput, 'design' | 'reviewRequired' | 'outOfSync'>;

/** Rounds of check-and-retry before the runs still unreachable are left unassigned. */
const MAX_ROUNDS = 8;

/** Runs among `runs` whose feed from their output has no wire that passes (NO_VALID_WIRE errors). */
export function unreachableRuns(design: Design, runs: readonly Run[], wiring: Wiring): Run[] {
  if (!runs.length) return [];
  const check = checkDesign({ ...wiring, design });
  const failing = new Set(
    check.messages
      .filter((item) => item.code === 'NO_VALID_WIRE' && item.severity === 'error')
      .map((item) => item.entityRef),
  );
  return runs.filter((run) => {
    const result = check.runs[run.key];
    return result !== undefined && failing.has(result.entityRef);
  });
}

/**
 * `autoAssignRuns`, but a run is never left on an output no wire can reach: one that construction,
 * environment, ampacity or voltage drop rules out there. Each round runs the design checks once; the runs
 * this call placed that fail are taken off and barred from that output, then placed again, so they can
 * land on another supply, and the room they gave back can take other runs. Runs that no output can serve
 * stay unassigned, for the dealer to place and see why. Runs already on an output are left as they are.
 * Returns how many runs this call placed.
 */
export function autoAssignReachable(design: Design, context: PowerContext, wiring: Wiring): number {
  const before = new Set(design.runs.filter((run) => run.assignment).map((run) => run.key));
  const placed = () => design.runs.filter((run) => run.assignment && !before.has(run.key));
  const barred = new Set<string>();
  for (let round = 0; ; round += 1) {
    autoAssignRuns(design, context, barred);
    const unreachable = unreachableRuns(design, placed(), wiring);
    if (!unreachable.length) break;
    for (const run of unreachable) {
      barred.add(placementKey(run.key, run.assignment!.equipmentId, run.assignment!.port));
      delete run.assignment;
    }
    if (round + 1 >= MAX_ROUNDS) break;
  }
  return placed().length;
}

/**
 * `placeConfiguratorSupplies`, but a run is not left on a planned output no wire can reach. The plan names
 * each run's supply and output, so there is nowhere else to try: such runs stay unassigned, a supply this
 * call added that ends up carrying nothing is not added, and neither is a cabinet added only to hold it.
 * Returns the number of supplies added.
 */
export function placeConfiguratorSuppliesReachable(
  design: Design,
  context: PowerContext,
  addCabinetFor: (spaceId: string) => string,
  wiring: Wiring,
): number {
  const runsBefore = new Set(design.runs.filter((run) => run.assignment).map((run) => run.key));
  const equipmentBefore = new Set(design.project.equipment.map((item) => item.id));
  const cabinetsBefore = new Set(design.site.cabinets.map((cabinet) => cabinet.id));
  placeConfiguratorSupplies(design, context, addCabinetFor);
  const placed = design.runs.filter((run) => run.assignment && !runsBefore.has(run.key));
  for (const run of unreachableRuns(design, placed, wiring)) delete run.assignment;
  const carried = new Set(design.runs.map((run) => run.assignment?.equipmentId));
  for (const item of [...design.project.equipment])
    if (!equipmentBefore.has(item.id) && !carried.has(item.id)) removeSupply(design, item.id);
  const used = new Set(design.project.equipment.map((item) => item.enclosure));
  for (const cabinet of [...design.site.cabinets])
    if (!cabinetsBefore.has(cabinet.id) && !used.has(cabinet.id)) removeCabinet(design, cabinet.id);
  return design.project.equipment.filter((item) => !equipmentBefore.has(item.id)).length;
}

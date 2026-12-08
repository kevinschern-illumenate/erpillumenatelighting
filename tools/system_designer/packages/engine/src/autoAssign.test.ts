import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { CatalogItemSchema } from '@ill/core-schemas/catalog';
import { DesignSchema, type Design } from '@ill/core-schemas/design';
import { BuildsSchema, LineSchema, type Builds, type Line } from '@ill/core-schemas/open-design';
import { WireTypeSchema } from '@ill/core-schemas/wire';
import { codeTables } from '@ill/data/codeTables';
import {
  autoAssignReachable,
  placeConfiguratorSuppliesReachable,
  unreachableRuns,
  type Wiring,
} from './autoAssign';
import { checkDesign, vdLimits } from './designCheck';
import { expandRuns } from './expand';
import {
  assignmentProblem,
  autoAssignRuns,
  catalogMap,
  placeConfiguratorSupplies,
  placementKey,
  syncScheduleSupplies,
} from './power';
import { addCabinet, distanceDefaults } from './site';

const fixtures = new URL('../../core-schemas/fixtures/', import.meta.url);
const read = (path: string) => JSON.parse(readFileSync(new URL(path, fixtures), 'utf8'));
const opened = read('open-design/expected.json');
const lines = LineSchema.array().parse(opened.lines) as Line[];
const builds = BuildsSchema.parse(opened.builds) as Builds;
const payload = read('catalog/payload.json');
const products = (payload.items as unknown[]).map((item) => CatalogItemSchema.parse(item));
const wires = (payload.wires as unknown[]).map((wire) => WireTypeSchema.parse(wire));
const context = { catalog: catalogMap(products), lines, builds };
const wiring: Wiring = {
  products,
  lines,
  wires,
  codeTables,
  limits: vdLimits({ vd_target_class2_pct: 3, vd_target_line_pct: 3 }),
};
const defaults = distanceDefaults({});

/** The fixture schedule with its two supplies (line H1) brought into a Kitchen cabinet, nothing assigned. */
function design(): Design {
  const { spaces, runs } = expandRuns(lines, builds, { groupThresholdQty: 6, defaultHomeRunFt: 10 });
  const base = DesignSchema.parse(read('designs/valid/minimal.json'));
  const value: Design = { ...base, site: { ...base.site, spaces, cabinets: [] }, runs, zones: [], overrides: [] };
  const kitchen = addCabinet(value, 'space-kitchen', defaults);
  syncScheduleSupplies(value, context, () => kitchen);
  return value;
}
const noWireErrors = (value: Design) =>
  checkDesign({ ...wiring, design: value }).messages.filter(
    (item) => item.code === 'NO_VALID_WIRE' && item.severity === 'error',
  );

describe('auto-assign keeps runs off outputs no wire reaches', () => {
  it('plain first fit puts the wet tape run where no wire passes', () => {
    // The case autoAssignReachable exists for; if the fixture changes so this no longer happens, the
    // tests below prove nothing.
    const value = design();
    autoAssignRuns(value, context);
    const placed = value.runs.filter((run) => run.assignment);
    expect(unreachableRuns(value, placed, wiring).map((run) => run.key)).toEqual(['b1tape:1:1']);
    expect(noWireErrors(value)).toHaveLength(1);
  });

  it('leaves no run it placed without a wire, and fills the room that run gave back', () => {
    const plain = design();
    autoAssignRuns(plain, context);
    const value = design();
    const placed = autoAssignReachable(value, context, wiring);
    expect(noWireErrors(value)).toEqual([]);
    expect(value.runs.find((run) => run.key === 'b1tape:1:1')?.assignment).toBeUndefined();
    expect(placed).toBe(value.runs.filter((run) => run.assignment).length);
    // Everything else plain first fit placed is still placed, and every output stays within its limits.
    const kept = plain.runs.filter((run) => run.assignment && run.key !== 'b1tape:1:1').map((run) => run.key);
    for (const key of kept) expect(value.runs.find((run) => run.key === key)?.assignment).toBeDefined();
    for (const supply of value.project.equipment) {
      const keys = value.runs.filter((run) => run.assignment?.equipmentId === supply.id).map((run) => run.key);
      expect(assignmentProblem(value, context, keys, supply.id, 'OUT1')).toBeNull();
    }
    // A second pass has nothing more it may place.
    expect(autoAssignReachable(value, context, wiring)).toBe(0);
  });

  it('never moves or removes a run that was already on an output', () => {
    const value = design();
    autoAssignRuns(value, context);
    const before = value.runs.find((run) => run.key === 'b1tape:1:1')!.assignment;
    expect(before).toBeDefined();
    autoAssignReachable(value, context, wiring);
    expect(value.runs.find((run) => run.key === 'b1tape:1:1')!.assignment).toEqual(before);
  });

  it('autoAssignRuns skips barred placements', () => {
    const value = design();
    const all = new Set(
      value.runs.flatMap((run) => value.project.equipment.map((supply) => placementKey(run.key, supply.id, 'OUT1'))),
    );
    expect(autoAssignRuns(value, context, all)).toBe(0);
    expect(value.runs.some((run) => run.assignment)).toBe(false);
  });
});

/** The fixture schedule with no supplies or cabinets yet, for the configurator's plan. */
function bare(): Design {
  const value = design();
  value.project.equipment = [];
  value.site.cabinets = [];
  return value;
}
const shape = (value: Design) => ({
  equipment: value.project.equipment.map((item) => [item.id, item.catalogId, item.enclosure]),
  cabinets: value.site.cabinets.map((cabinet) => cabinet.spaceId),
  assigned: value.runs.filter((run) => run.assignment).map((run) => [run.key, run.assignment]),
});

describe('configurator supplies keep runs off outputs no wire reaches', () => {
  it('places exactly the plan when every planned run has a wire', () => {
    const plain = bare();
    const added = placeConfiguratorSupplies(plain, context, (spaceId) => addCabinet(plain, spaceId, defaults));
    const value = bare();
    expect(
      placeConfiguratorSuppliesReachable(value, context, (spaceId) => addCabinet(value, spaceId, defaults), wiring),
    ).toBe(added);
    expect(shape(value)).toEqual(shape(plain));
    expect(noWireErrors(value)).toEqual([]);
  });

  it('leaves unreachable runs unassigned and does not add a supply only they would use', () => {
    const plain = bare();
    placeConfiguratorSupplies(plain, context, (spaceId) => addCabinet(plain, spaceId, defaults));
    const group = plain.runs.filter((run) => run.lineKey === 'd1group' && run.assignment);
    const groupSupply = group[0]!.assignment!.equipmentId;
    // Only the group's runs are on that supply, so making them unreachable leaves it carrying nothing.
    expect(plain.runs.filter((run) => run.assignment?.equipmentId === groupSupply).map((run) => run.key)).toEqual(
      group.map((run) => run.key),
    );
    const far = (value: Design) => {
      // A 5000 ft home run: voltage drop rules out every cable in the catalog.
      for (const run of value.runs) if (run.lineKey === 'd1group') run.homeRunLengthFt = 5000;
    };
    far(plain);
    expect(noWireErrors(plain).length).toBeGreaterThan(0);

    const value = bare();
    far(value);
    const added = placeConfiguratorSuppliesReachable(
      value,
      context,
      (spaceId) => addCabinet(value, spaceId, defaults),
      wiring,
    );
    expect(noWireErrors(value)).toEqual([]);
    expect(value.runs.filter((run) => run.lineKey === 'd1group').every((run) => !run.assignment)).toBe(true);
    const planned = plain.project.equipment.filter((item) => item.id !== groupSupply);
    expect(added).toBe(planned.length);
    expect(value.project.equipment.map((item) => item.catalogId)).toEqual(planned.map((item) => item.catalogId));
    // Every cabinet left holds a supply, and every other planned run kept its place.
    const used = new Set(value.project.equipment.map((item) => item.enclosure));
    expect(value.site.cabinets.every((cabinet) => used.has(cabinet.id))).toBe(true);
    expect(value.runs.filter((run) => run.assignment)).toHaveLength(
      plain.runs.filter((run) => run.assignment && run.lineKey !== 'd1group').length,
    );
  });
});

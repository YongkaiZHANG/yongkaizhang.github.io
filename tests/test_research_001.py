"""Cross-check Research 001 data using exact rational circuit arithmetic."""

from fractions import Fraction
from itertools import product
import json
import os
from pathlib import Path
import unittest
from xml.etree import ElementTree

SERIES = Path(__file__).resolve().parents[1] / 'research' / 'adaptive-power-grid'
MODELS = {'A': (Fraction(1, 20), Fraction(7, 20)),
          'B': (Fraction(7, 20), Fraction(1, 20))}
LOAD = Fraction(3, 50)
BUDGET = Fraction(1, 50)
CAPACITY = Fraction(1, 250)


def reference(widths, internal):
    metal = tuple(Fraction(resistance, width) for resistance, width in zip((2, 4), widths))
    first, second = (external + hidden for external, hidden in zip(metal, internal))
    currents = (LOAD * second / (first + second), LOAD * first / (first + second))
    drop = first * currents[0]
    utilization = tuple(current / (CAPACITY * width) for current, width in zip(currents, widths))
    ports = tuple(resistance * current for resistance, current in zip(metal, currents))
    return drop, currents, utilization, ports


def cost(widths):
    return 100 * widths[0] + 200 * widths[1], widths


class Research001Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = os.environ.get('RESEARCH_001_RESULTS', SERIES / 'pdn_research_001_results.json')
        cls.data = json.loads(Path(source).read_text())

    def test_exact_width_sweep(self):
        candidates = sorted(product(range(1, 41), repeat=2), key=cost)
        self.assertEqual(self.data['width_candidates'], len(candidates))
        self.assertEqual(self.data['network_checks'], 2 * len(candidates))

        def feasible(widths, model):
            drop, _, utilization, _ = reference(widths, MODELS[model])
            return drop <= BUDGET and max(utilization) <= 1

        both = [w for w in candidates if all(feasible(w, model) for model in MODELS)]
        choices = {
            'equal_current': (8, 8),
            'uniform_robust': next(w for w in both if w[0] == w[1]),
            'nominal_optimum': next(w for w in candidates if feasible(w, 'A')),
            'two_scenario_optimum': both[0],
        }
        self.assertEqual(choices, {'equal_current': (8, 8), 'uniform_robust': (12, 12),
                                   'nominal_optimum': (15, 1), 'two_scenario_optimum': (13, 7)})
        self.assertEqual(set(self.data['designs']), set(choices))
        for name, widths in choices.items():
            design = self.data['designs'][name]
            self.assertEqual(design['width_um'], list(widths), name)
            self.assertEqual(design['area_um2'], cost(widths)[0], name)
            for model, internal in MODELS.items():
                with self.subTest(design=name, model=model):
                    result = design['scenarios'][model]
                    drop, currents, utilization, ports = reference(widths, internal)
                    self.assertAlmostEqual(result['internal_drop_mV'], float(1000 * drop), delta=1e-10)
                    self.assertEqual(result['pass'], feasible(widths, model))
                    for key, values, units in [('branch_current_mA', currents, 1000),
                                              ('port_drop_mV', ports, 1000),
                                              ('EM_utilization', utilization, 1)]:
                        self.assertEqual(len(result[key]), len(values))
                        for actual, expected in zip(result[key], values):
                            self.assertAlmostEqual(actual, float(units * expected), delta=1e-10)

    def test_diagnostics_and_gradient(self):
        for key in ('max_reduction_voltage_error_V', 'max_analytic_error_V_or_A', 'max_KCL_residual_A'):
            self.assertGreaterEqual(self.data[key], 0)
            self.assertLess(self.data[key], 1e-12)
        self.assertGreaterEqual(self.data['gradient_error_V_per_um'], 0)
        self.assertLess(self.data['gradient_error_V_per_um'], 1e-10)
        widths = self.data['designs']['two_scenario_optimum']['width_um']
        _, currents, _, _ = reference(widths, MODELS['A'])
        # Differentiate the parallel equivalent resistance with respect to each external width.
        expected = [-current ** 2 * resistance / (LOAD * width ** 2)
                    for current, resistance, width in zip(currents, (2, 4), widths)]
        for key in ('adjoint_V_per_um', 'finite_difference_V_per_um'):
            self.assertEqual(len(self.data[key]), len(expected))
            for actual, derivative in zip(self.data[key], expected):
                self.assertAlmostEqual(actual, float(derivative), delta=1e-10)


    def test_published_plot_data(self):
        cases = json.loads((SERIES / 'pdn_research_001_results.json').read_text())['designs']
        plots = {
            'load-drop': {'values': {key: {model: entry['internal_drop_mV']
                                          for model, entry in design['scenarios'].items()}
                                     for key, design in cases.items()}, 'limit': 20},
            'metal-utilization': {
                'values': {key: {model: 100 * max(entry['EM_utilization'])
                                 for model, entry in design['scenarios'].items()}
                           for key, design in cases.items()}, 'limit': 100},
            'metal-area': {'values': {key: design['area_um2'] for key, design in cases.items()},
                           'passes_both': {key: all(case['pass'] for case in design['scenarios'].values())
                                           for key, design in cases.items()}},
        }
        for name, expected in plots.items():
            with self.subTest(plot=name):
                root = ElementTree.parse(SERIES / 'figures' / (name + '.svg'))
                description = root.find('.//{http://purl.org/dc/elements/1.1/}description')
                self.assertEqual(json.loads(description.text), expected)

    def test_local_svg_assets_have_no_active_or_external_content(self):
        diagrams = SERIES.parents[1] / 'assets' / 'diagrams'
        for path in [*SERIES.glob('figures/*.svg'), *diagrams.glob('*.svg')]:
            with self.subTest(path=path.name):
                for element in ElementTree.parse(path).iter():
                    self.assertNotIn(element.tag.split('}')[-1], {'script', 'foreignObject', 'image'})
                    for name, value in element.attrib.items():
                        attribute = name.split('}')[-1]
                        self.assertFalse(attribute.lower().startswith('on'))
                        if attribute == 'href':
                            self.assertTrue(value.startswith('#'))
                        for reference in value.split('url(')[1:]:
                            self.assertTrue(reference.startswith('#'))

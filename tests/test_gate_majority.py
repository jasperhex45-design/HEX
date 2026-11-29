import pytest

from hexagent import gate


def test_majority_takes_the_side_most_runs_picked():
    assert gate.majority(['左', '右', '左']) == '左'
    assert gate.majority(['右']) == '右'


@pytest.mark.parametrize('bad', [[], ['左', '右'], ['左', '同', '右']])
def test_majority_rejects_even_or_invalid_votes(bad):
    with pytest.raises(ValueError):
        gate.majority(bad)

from typing import get_args

import pytest
from factories import in_cm, in_inches

from trendline.sizes import (
    BRA_SIZES,
    DRESS_SIZES,
    JACKET_SIZES,
    OFF_CHART,
    SHIRT_SIZES,
    TROUSER_SIZES,
    BraSystem,
    DressSystem,
    JacketSystem,
    ShirtSystem,
    TrouserSystem,
)


@pytest.mark.parametrize(
    ("system", "taken", "size"),
    [
        pytest.param(
            "UK", in_inches(chest=36, waist=31, hip=39), "14", id="waist is largest"
        ),
        pytest.param(
            "UK", in_inches(chest=42, waist=31, hip=39), "18", id="chest is largest"
        ),
        pytest.param(
            "UK",
            in_inches(chest=36, waist=29, hip=47.25),
            "20",
            id="hip is right on a size",
        ),
        pytest.param(
            "UK",
            in_inches(chest=37.4, waist=30.4, hip=40.4),
            "12",
            id="just under the next size",
        ),
        pytest.param("UK", in_inches(chest=30, waist=24, hip=34), "6", id="smallest"),
        pytest.param("UK", in_inches(chest=36, waist=29), None, id="one missing"),
        pytest.param(
            "US",
            in_inches(chest=37.4, waist=29, hip=39),
            "8",
            id="US just under halfway to 10",
        ),
        pytest.param(
            "US", in_inches(chest=37.5, waist=29, hip=39), "10", id="US halfway goes up"
        ),
        pytest.param(
            "US", in_inches(chest=34, waist=27, hip=44), "14", id="US hip is largest"
        ),
        pytest.param(
            "US",
            in_inches(chest=30, waist=30, hip=40),
            "8",
            id="US one under the chart",
        ),
        pytest.param(
            "US", in_inches(chest=30.6, waist=23.6, hip=33.6), "00", id="US smallest"
        ),
        pytest.param(
            "US",
            in_inches(chest=30.4, waist=23.4, hip=33.4),
            OFF_CHART,
            id="US under the chart",
        ),
        pytest.param(
            "US", in_inches(chest=52.9, waist=45, hip=55), "26", id="US largest"
        ),
        pytest.param(
            "US",
            in_inches(chest=53, waist=30, hip=40),
            OFF_CHART,
            id="US one over the chart",
        ),
        pytest.param(
            "DE/NL", in_cm(chest=88, waist=72, hip=97), "38", id="DE on a size"
        ),
        pytest.param(
            "DE/NL",
            in_cm(chest=89.9, waist=72, hip=97),
            "38",
            id="DE just under halfway to 40",
        ),
        pytest.param(
            "DE/NL", in_cm(chest=90, waist=72, hip=97), "40", id="DE halfway goes up"
        ),
        pytest.param(
            "DE/NL", in_cm(chest=80, waist=65, hip=103), "42", id="DE hip is largest"
        ),
        pytest.param(
            "DE/NL", in_cm(chest=74.1, waist=60.6, hip=84.1), "32", id="DE smallest"
        ),
        pytest.param(
            "DE/NL",
            in_cm(chest=73.9, waist=60.4, hip=83.9),
            OFF_CHART,
            id="DE under the chart",
        ),
        pytest.param(
            "DE/NL", in_cm(chest=148.9, waist=100, hip=120), "60", id="DE largest"
        ),
        pytest.param(
            "DE/NL",
            in_cm(chest=149, waist=100, hip=120),
            OFF_CHART,
            id="DE over the chart",
        ),
    ],
)
def test_dress_size_is_the_largest_of_chest_waist_and_hip(system, taken, size):
    assert DRESS_SIZES[system](taken) == size


@pytest.mark.parametrize(
    ("system", "taken", "size"),
    [
        pytest.param(
            "UK", in_inches(underbust=34.8, chest=39.9), "34DD", id="both between sizes"
        ),
        pytest.param(
            "UK", in_inches(underbust=35, chest=37.5), "36C", id="halfway goes up"
        ),
        pytest.param(
            "UK",
            in_inches(underbust=26.8, chest=32.3),
            "26E",
            id="halfway in tenths of an inch",
        ),
        pytest.param(
            "UK", in_inches(underbust=40, chest=39), "40AA", id="chest is smaller"
        ),
        pytest.param(
            "UK", in_inches(underbust=30, chest=50), "30J", id="past the largest cup"
        ),
        pytest.param("UK", in_inches(underbust=34), None, id="one missing"),
        pytest.param(
            "EU", in_cm(underbust=87, chest=107), "85D", id="EU first example"
        ),
        pytest.param(
            "EU",
            in_cm(underbust=72.4, chest=87.4),
            "70B",
            id="EU band just under halfway",
        ),
        pytest.param(
            "EU", in_cm(underbust=72.5, chest=87.5), "75B", id="EU band halfway goes up"
        ),
        pytest.param("EU", in_cm(underbust=75, chest=89), "75A", id="EU top of a cup"),
        pytest.param(
            "EU", in_cm(underbust=75, chest=89.1), "75B", id="EU just over a cup"
        ),
        pytest.param(
            "EU", in_cm(underbust=75, chest=85.1), "75AA", id="EU smallest cup"
        ),
        pytest.param(
            "EU",
            in_cm(underbust=75, chest=85),
            OFF_CHART,
            id="EU under the smallest cup",
        ),
        pytest.param("EU", in_cm(underbust=75, chest=103), "75H", id="EU largest cup"),
        pytest.param(
            "EU",
            in_cm(underbust=75, chest=103.1),
            OFF_CHART,
            id="EU over the largest cup",
        ),
        pytest.param(
            "EU", in_cm(underbust=57.5, chest=70.5), "60A", id="EU smallest band"
        ),
        pytest.param(
            "EU",
            in_cm(underbust=57.4, chest=69.4),
            OFF_CHART,
            id="EU under the smallest band",
        ),
        pytest.param(
            "EU", in_cm(underbust=127.4, chest=142.4), "125B", id="EU largest band"
        ),
        pytest.param(
            "EU",
            in_cm(underbust=127.5, chest=140.5),
            OFF_CHART,
            id="EU over the largest band",
        ),
        pytest.param("US", in_inches(underbust=39, chest=43), "40D", id="US example"),
        pytest.param(
            "US",
            in_inches(underbust=38.4, chest=42),
            "38D",
            id="US band to the nearest inch",
        ),
        pytest.param(
            "US", in_inches(underbust=38.5, chest=42.5), "40D", id="US odd band goes up"
        ),
        pytest.param(
            "US",
            in_inches(underbust=34, chest=38.4),
            "34D",
            id="US cup just under halfway",
        ),
        pytest.param(
            "US",
            in_inches(underbust=34, chest=38.5),
            "34DD/E",
            id="US cup halfway goes up",
        ),
        pytest.param(
            "US", in_inches(underbust=34, chest=40), "34DDD/F", id="US letters after D"
        ),
        pytest.param(
            "US", in_inches(underbust=34, chest=33), "34AA", id="US less than an inch"
        ),
        pytest.param(
            "US", in_inches(underbust=34, chest=49.4), "34O", id="US largest cup"
        ),
        pytest.param(
            "US",
            in_inches(underbust=34, chest=49.5),
            OFF_CHART,
            id="US over the largest cup",
        ),
        pytest.param(
            "US", in_inches(underbust=26.5, chest=29.5), "28C", id="US smallest band"
        ),
        pytest.param(
            "US",
            in_inches(underbust=26.4, chest=29.4),
            OFF_CHART,
            id="US under the smallest band",
        ),
        pytest.param(
            "US", in_inches(underbust=58.4, chest=61.4), "58C", id="US largest band"
        ),
        pytest.param(
            "US",
            in_inches(underbust=58.5, chest=61.5),
            OFF_CHART,
            id="US over the largest band",
        ),
        pytest.param("AU/NZ", in_cm(underbust=75, chest=89), "12A", id="AU on a band"),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=72.4, chest=87.4),
            "10B",
            id="AU band just under halfway",
        ),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=72.5, chest=87.5),
            "12B",
            id="AU band halfway goes up",
        ),
        pytest.param(
            "AU/NZ", in_cm(underbust=80, chest=101), "14DD", id="AU letters after D"
        ),
        pytest.param(
            "AU/NZ", in_cm(underbust=80, chest=103), "14E", id="AU cup after DD"
        ),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=80, chest=90),
            OFF_CHART,
            id="AU under the smallest cup",
        ),
        pytest.param(
            "AU/NZ", in_cm(underbust=80, chest=110), "14H", id="AU largest cup"
        ),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=80, chest=110.1),
            OFF_CHART,
            id="AU over the largest cup",
        ),
        pytest.param(
            "AU/NZ", in_cm(underbust=61.5, chest=74.5), "8A", id="AU smallest band"
        ),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=61.4, chest=74.4),
            OFF_CHART,
            id="AU under the smallest band",
        ),
        pytest.param(
            "AU/NZ", in_cm(underbust=107.4, chest=122.4), "24B", id="AU largest band"
        ),
        pytest.param(
            "AU/NZ",
            in_cm(underbust=107.5, chest=122.5),
            OFF_CHART,
            id="AU over the largest band",
        ),
    ],
)
def test_bra_size_is_the_underbust_and_how_much_more_the_chest_is(system, taken, size):
    assert BRA_SIZES[system](taken) == size


@pytest.mark.parametrize(
    ("systems", "charts"),
    [
        pytest.param(DressSystem, DRESS_SIZES, id="dress"),
        pytest.param(BraSystem, BRA_SIZES, id="bra"),
        pytest.param(TrouserSystem, TROUSER_SIZES, id="trousers"),
        pytest.param(ShirtSystem, SHIRT_SIZES, id="shirt"),
        pytest.param(JacketSystem, JACKET_SIZES, id="jacket"),
    ],
)
def test_every_size_system_has_its_own_chart(systems, charts):
    assert set(get_args(systems)) <= set(charts)


@pytest.mark.parametrize(
    ("sizes", "system", "taken", "size"),
    [
        pytest.param(
            TROUSER_SIZES, "in", in_inches(waist=30), "30", id="trousers on a size"
        ),
        pytest.param(
            TROUSER_SIZES,
            "in",
            in_inches(waist=29.9),
            "28",
            id="trousers between sizes go down",
        ),
        pytest.param(
            TROUSER_SIZES, "in", in_cm(waist=71), "28", id="trousers smallest"
        ),
        pytest.param(
            TROUSER_SIZES,
            "in",
            in_cm(waist=70.9),
            OFF_CHART,
            id="trousers under the chart",
        ),
        pytest.param(
            TROUSER_SIZES, "in", in_cm(waist=110.9), "42", id="trousers largest"
        ),
        pytest.param(
            TROUSER_SIZES,
            "in",
            in_cm(waist=111),
            OFF_CHART,
            id="trousers over the chart",
        ),
        pytest.param(
            SHIRT_SIZES, "in", in_inches(neck=15.5), "15.5", id="shirt on a size"
        ),
        pytest.param(
            SHIRT_SIZES,
            "in",
            in_inches(neck=15.2),
            "15.5",
            id="shirt between sizes goes up",
        ),
        pytest.param(
            SHIRT_SIZES,
            "in",
            in_inches(neck=18.1),
            "19",
            id="shirt past 18 goes to 19",
        ),
        pytest.param(
            SHIRT_SIZES, "in", in_inches(neck=14.1), "14.5", id="shirt smallest"
        ),
        pytest.param(
            SHIRT_SIZES,
            "in",
            in_inches(neck=14),
            OFF_CHART,
            id="shirt under the chart",
        ),
        pytest.param(SHIRT_SIZES, "in", in_inches(neck=20), "20", id="shirt largest"),
        pytest.param(
            SHIRT_SIZES,
            "in",
            in_inches(neck=20.1),
            OFF_CHART,
            id="shirt over the chart",
        ),
        pytest.param(
            SHIRT_SIZES,
            "cm",
            in_cm(neck=40.2),
            "41",
            id="shirt cm between sizes goes up",
        ),
        pytest.param(
            SHIRT_SIZES, "cm", in_cm(neck=51), "52", id="shirt cm 51 goes to 52"
        ),
        pytest.param(SHIRT_SIZES, "cm", in_cm(neck=35.1), "36", id="shirt cm smallest"),
        pytest.param(
            SHIRT_SIZES, "cm", in_cm(neck=35), OFF_CHART, id="shirt cm under the chart"
        ),
        pytest.param(SHIRT_SIZES, "cm", in_cm(neck=54), "54", id="shirt cm largest"),
        pytest.param(
            SHIRT_SIZES, "cm", in_cm(neck=54.1), OFF_CHART, id="shirt cm over the chart"
        ),
        pytest.param(
            JACKET_SIZES, "UK/US", in_inches(chest=40), "40", id="jacket up to its size"
        ),
        pytest.param(
            JACKET_SIZES,
            "UK/US",
            in_inches(chest=40.1),
            "42",
            id="jacket over a size goes up",
        ),
        pytest.param(
            JACKET_SIZES, "UK/US", in_inches(chest=34.1), "36", id="jacket smallest"
        ),
        pytest.param(
            JACKET_SIZES,
            "UK/US",
            in_inches(chest=34),
            OFF_CHART,
            id="jacket under the chart",
        ),
        pytest.param(
            JACKET_SIZES, "UK/US", in_inches(chest=50), "50", id="jacket largest"
        ),
        pytest.param(
            JACKET_SIZES,
            "UK/US",
            in_inches(chest=50.1),
            OFF_CHART,
            id="jacket over the chart",
        ),
        pytest.param(
            JACKET_SIZES, "EU", in_cm(chest=98), "50", id="jacket EU first of a range"
        ),
        pytest.param(
            JACKET_SIZES,
            "EU",
            in_cm(chest=97.9),
            "48",
            id="jacket EU just under a range",
        ),
        pytest.param(
            JACKET_SIZES, "EU", in_cm(chest=101.9), "50", id="jacket EU end of a range"
        ),
        pytest.param(
            JACKET_SIZES, "EU", in_cm(chest=78), "40", id="jacket EU smallest"
        ),
        pytest.param(
            JACKET_SIZES,
            "EU",
            in_cm(chest=77.9),
            OFF_CHART,
            id="jacket EU under the chart",
        ),
        pytest.param(
            JACKET_SIZES, "EU", in_cm(chest=157.9), "78", id="jacket EU largest"
        ),
        pytest.param(
            JACKET_SIZES,
            "EU",
            in_cm(chest=158),
            OFF_CHART,
            id="jacket EU over the chart",
        ),
        pytest.param(SHIRT_SIZES, "cm", in_cm(waist=80), None, id="missing"),
        pytest.param(SHIRT_SIZES, "cm", in_cm(neck=52), "52", id="shirt cm up to 52"),
        pytest.param(
            TROUSER_SIZES, "EU", in_cm(waist=66), "40", id="trousers EU smallest"
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=65.9),
            OFF_CHART,
            id="trousers EU under the chart",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=69.9),
            "40",
            id="trousers EU end of a 4 cm range",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=70),
            "42",
            id="trousers EU start of the next",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=89.9),
            "50",
            id="trousers EU last 4 cm range",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=90),
            "52",
            id="trousers EU first 5 cm range",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=94.9),
            "52",
            id="trousers EU end of a 5 cm range",
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=95),
            "54",
            id="trousers EU start of the next 5 cm range",
        ),
        pytest.param(
            TROUSER_SIZES, "EU", in_cm(waist=149.9), "74", id="trousers EU largest"
        ),
        pytest.param(
            TROUSER_SIZES,
            "EU",
            in_cm(waist=150),
            OFF_CHART,
            id="trousers EU over the chart",
        ),
    ],
)
def test_size_comes_from_one_measurement(sizes, system, taken, size):
    assert sizes[system](taken) == size

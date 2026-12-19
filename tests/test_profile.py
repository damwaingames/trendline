from trendline.store import Store


def test_changing_a_setting_keeps_the_others_and_none_clears_a_goal(run, data_dir):
    run("profile", "--height", "170cm", "--goal-bmi", "25", "--goal-body-fat", "20-25")
    result = run("profile", "--rate", "0.5", "--goal-bmi", "none")

    assert result.exit_code == 0, result.output
    with Store(data_dir) as store:
        profile = store.profile()
    assert (profile.height_cm, profile.rate, profile.goal_bmi) == (170, 0.5, None)
    assert profile.goal_body_fat == (20, 25)

"""Race timing, human/AI handoff and item physics without a display server."""
import math
import unittest
from unittest.mock import patch

from deskpet.desktop.race_model import BOOST_DURATION, FINISH_GRACE, THROW_RANGE, Race
from deskpet.desktop.race_track import RaceTrack


class RaceModelTest(unittest.TestCase):
    def setUp(self):
        self.track = RaceTrack([(0, 0, 1280, 720)])

    def grid(self, count=1):
        # Leave non-player racers coasting so collision times are observable.
        race = Race(self.track, list("甲乙丙")[:count], seed=7)
        self.enterContext(patch.object(race, "_bot", return_value=0))
        race.step(3.)
        return race

    def test_five_person_grid_keeps_rider_labels_apart_and_fits_smaller_screens(self):
        racers = Race(self.track, list("甲乙丙丁戊")).racers
        self.assertEqual([r.distance for r in racers], [0., -86., -172., -258., -344.])
        small = RaceTrack([(0, 0, 480, 320)])
        racers = Race(small, list("甲乙丙丁戊")).racers
        self.assertGreater(racers[-1].distance, -.18*small.length)
        self.assertLess(racers[-1].distance, racers[-2].distance)

    def test_start_clock_is_shared_and_countdown_cannot_be_skipped(self):
        race = Race(self.track, ["水灯心", "凛御银灰"], seed=8)
        player, ai = race.racers
        self.assertGreater(player.distance, ai.distance)
        race.step(2.99, accelerate=True)
        self.assertEqual((player.speed, ai.speed, race.elapsed, race.go_time), (0., 0., 0., 0.))
        self.assertFalse(race.drop_banana())
        self.assertFalse(race.throw(20., 50.))
        self.assertFalse(race.drift())
        race.step(.21, accelerate=True)
        self.assertAlmostEqual(race.elapsed, .2)
        self.assertAlmostEqual(race.go_time, .8)
        self.assertAlmostEqual(player.speed, race.acceleration*.2)
        self.assertAlmostEqual(player.distance, race.acceleration*.2**2/2)
        race.step(.3, accelerate=True)
        start = ai.speed
        race.step(.1, accelerate=True)
        self.assertAlmostEqual(ai.speed-start, race.acceleration*.1)
        self.assertAlmostEqual(player.speed, race.acceleration*.6)

    def test_control_handoff_preserves_inertia_and_items(self):
        race = self.grid(2)
        former, current = race.racers
        race.step(.25, accelerate=True)
        race.drop_banana()
        self.assertFalse(race.take_over(-1))
        self.assertFalse(race.take_over(2))
        self.assertTrue(race.take_over(1))
        race.step(.25, accelerate=True)
        self.assertAlmostEqual(former.speed, current.speed)
        self.assertGreater(former.banana_cd, 0.)
        self.assertEqual(current.banana_cd, 0.)
        race.step(.05, brake=True)
        self.assertAlmostEqual(former.speed-current.speed, .1*race.acceleration)
        race.step(.2, brake=True)
        self.assertEqual(current.speed, 0.)
        self.assertTrue(race.take_over(None))
        self.assertFalse(race.use_boost())
        self.assertFalse(race.throw(1, 2))
        self.assertFalse(race.drop_banana())
        self.assertFalse(race.drift())
        self.assertEqual(race.trajectory(1, 2), [])

    def test_corner_timing_rewards_precision_and_cannot_be_spammed(self):
        race = self.grid()
        racer, = race.racers
        self.assertTrue(math.isinf(race.next_turn(0)))
        racer.velocity = race.max_speed
        racer.distance = self.track.turns[0]-.24*racer.speed
        self.assertAlmostEqual(race.next_turn(0), .24)
        self.assertFalse(race.drift())
        race.step(.07)
        self.assertTrue(race.near_turn(0))
        self.assertTrue(race.drift())
        self.assertFalse(race.use_boost())
        race.step(.17)
        self.assertFalse(race.drift())
        for turn in self.track.turns[1:3]:
            racer.distance = turn+.03*racer.speed
            self.assertTrue(race.drift())
        self.assertEqual(racer.sp, 100)
        self.assertEqual(race.events, [("sp", 0, 25), ("sp", 0, 40), ("sp", 0, 35)])
        self.assertTrue(race.use_boost())
        self.assertFalse(race.drift())
        self.assertFalse(race.use_boost())
        self.assertEqual(racer.sp, 0)
        race.step(.1)
        self.assertAlmostEqual(racer.speed, race.max_speed+.2*race.acceleration)
        race.step(.1, accelerate=True, brake=True)
        self.assertAlmostEqual(racer.speed, race.max_speed)
        race.step(BOOST_DURATION-.2)
        self.assertEqual(racer.boost, 0.)
        self.assertGreater(racer.speed, race.max_speed)
        race.step(1., accelerate=True)
        self.assertAlmostEqual(racer.speed, race.max_speed)
        racer.distance = self.track.turns[2]+self.track.length
        self.assertTrue(race.drift())

    def test_banana_first_contact_in_substep_across_lap_seam(self):
        race = self.grid(3)
        owner, slower, faster = race.racers
        owner.distance = self.track.length
        slower.distance, slower.velocity = self.track.length-.8, 130.
        faster.distance, faster.velocity = -.9, 200.
        self.assertTrue(race.drop_banana())
        self.assertFalse(race.drop_banana())
        race.step(1./120.)
        self.assertFalse(race.bananas)
        self.assertEqual(race.events, [("hit", 2, 1.)])
        self.assertEqual((owner.slow, slower.slow, faster.speed), (0., 0., 100.))
        start = faster.distance
        race.step(1.)
        self.assertAlmostEqual(faster.distance-start, 100.)
        self.assertEqual(faster.speed, 200.)

    def test_peel_expires_after_three_seconds_without_hitting_owner(self):
        race = self.grid()
        self.assertTrue(race.drop_banana())
        race.step(2.99, accelerate=True)
        self.assertAlmostEqual(race.bananas[0].life, .01)
        race.step(.01)
        self.assertFalse(race.bananas)
        self.assertFalse(race.events)
        self.assertFalse(race.drop_banana())
        race.step(3.)
        self.assertTrue(race.drop_banana())

    def test_aim_power_parabola_and_live_hit_match_the_preview(self):
        race = self.grid(2)
        owner, target = race.racers
        target.distance = 320.
        pos = self.track.sample(target.distance)
        goal = pos.x, pos.y-40.
        preview = race.trajectory(*goal)
        self.assertEqual(preview[-1], goal)
        self.assertLess(preview[12][1], preview[0][1])
        far = race.trajectory(goal[0]+2000., goal[1])
        self.assertAlmostEqual(math.dist(far[0], far[-1]), THROW_RANGE)
        self.assertTrue(race.throw(*goal))
        self.assertFalse(race.throw(*goal))
        ball, = race.snowballs
        race.step(ball.duration*.5)
        self.assertAlmostEqual(ball.x, preview[12][0])
        self.assertAlmostEqual(ball.y, preview[12][1])
        race.step(ball.duration*.5)
        self.assertFalse(race.snowballs)
        self.assertGreater(target.slow, .8)
        self.assertEqual(owner.slow, 0.)
        self.assertEqual(race.events, [("hit", 1, 1.)])
        race.step(4.)
        self.assertTrue(race.throw(*goal))

    def test_aim_on_ceiling_bends_inwards_at_negative_desktop_coordinates(self):
        track = RaceTrack([(-1600, -900, 1600, 900), (0, -900, 1280, 720)])
        race = Race(track, ["甲"])
        race.step(3.)
        for n in range(100):
            distance = track.length*n/100.
            pos = track.sample(distance)
            if pos.x < -500. and abs(pos.angle) == 180.:
                break
        else:
            self.fail("Missing left-hand monitor ceiling")
        race.racers[0].distance = distance
        points = race.trajectory(pos.x-220., pos.y+40.)
        self.assertGreater(points[12][1], points[0][1])
        self.assertLess(points[0][0], 0.)

    def test_gap_uses_splits_instead_of_dividing_by_current_speed(self):
        race = self.grid(2)
        leader, trailer = race.racers
        race.step(1.4, accelerate=True)
        trailer.distance = leader.distance
        race.step(.8, brake=True)
        self.assertEqual((leader.speed, trailer.speed), (0., 0.))
        self.assertAlmostEqual(race.gap(0), 0.)
        self.assertAlmostEqual(race.gap(1), .8, delta=.001)
        race.step(2.)
        self.assertAlmostEqual(race.gap(1), 2.8, delta=.001)
        trailer.distance = leader.distance
        self.assertEqual(race.gap(1), 0.)
        stop = leader.distance
        race.step(.4, accelerate=True)
        trailer.distance = stop+race.acceleration*.2**2/2
        self.assertAlmostEqual(race.gap(1), .2, delta=.015)

    def test_shared_finish_time_interpolation_resolves_a_photo_finish(self):
        race = self.grid(3)
        for racer, remaining in zip(race.racers, (.8, .35, .5)):
            racer.distance = race.finish_line-remaining
            racer.velocity = 200.
        race.step(.3)
        self.assertTrue(race.done)
        self.assertEqual(race.ranking(), [1, 2, 0])
        self.assertEqual([e[1] for e in race.events], [1, 2, 0])
        self.assertAlmostEqual(race.gap(0), .45/200.)
        self.assertFalse(race.take_over(2))
        self.assertFalse(race.drop_banana())

    def test_five_laps_ignore_frame_rate_and_stop_at_the_line(self):
        for dt in (1./30., .071, .4):
            race = self.grid()
            for _ in range(math.ceil(62./dt)):
                race.step(dt, accelerate=True)
            self.assertTrue(race.done)
            rider, = race.racers
            self.assertEqual(rider.distance, 5*self.track.length)
            expected = rider.distance/race.max_speed + .5*race.max_speed/race.acceleration
            self.assertAlmostEqual(rider.finish, expected)
            self.assertEqual(rider.speed, 0.)

    def test_winner_deadline_cannot_be_held_up_by_a_parked_rider(self):
        race = self.grid(2)
        winner, parked = race.racers
        race.take_over(1)
        winner.distance, winner.velocity = race.finish_line-1., 200.
        race.step(FINISH_GRACE, brake=True)
        self.assertFalse(race.done)
        race.step(.02, brake=True)
        self.assertTrue(race.done)
        self.assertIsNone(parked.finish)
        self.assertEqual(race.ranking()[0], 0)

    def test_ai_can_race_use_items_and_finish_if_user_walks_away(self):
        race = Race(self.track, list("甲乙丙丁戊"), seed=0)
        race.step(96.)
        self.assertTrue(race.done)
        self.assertIsNone(race.player)
        self.assertTrue({"sp", "hit", "boost", "finish"} <= {event[0] for event in race.events})
        self.assertGreater(race.racers[0].distance, 0.)
        self.assertTrue(any(r.finish for r in race.racers))

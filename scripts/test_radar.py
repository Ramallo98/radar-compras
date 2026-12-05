"""Offline regression checks. Synthetic fixtures, never live orders."""
import unittest
from unittest.mock import patch
import paper_bot as bot
import strategy_lab as lab
import research_ai as ai

CFG={"enabled":True,"size":1000,"stop":2,"target":4}
class Tests(unittest.TestCase):
    def test_roundtrip(self):
        a=bot.fresh()
        bot.execute(a,100,("buy","test"),600,600,CFG)
        self.assertAlmostEqual(a["cash"],9000)
        bot.execute(a,100,("sell","test"),1200,1200,CFG)
        self.assertEqual(a["btc"],0)
        self.assertLess(a["realized"],0)
        self.assertAlmostEqual(a["cash"],a["initial"]+a["realized"])
    def test_pause(self):
        a=bot.fresh()
        self.assertIsNone(bot.decision(a,100,"buy",600,600,{**CFG,"enabled":False}))
    def test_stop(self):
        a=bot.fresh()
        bot.execute(a,100,("buy","test"),600,600,CFG)
        self.assertEqual(bot.decision(a,95,"wait",660,660,CFG)[0],"sell")
    def test_budget(self):
        a=bot.fresh()
        a["volatility_1m"]=.05
        self.assertAlmostEqual(bot.risk_budget(a,CFG,600),50)
        bot.risk_update(a,600,None)
        a["realized"]=-101
        bot.risk_update(a,660,None)
        self.assertTrue(a["risk"]["blocked"])
        self.assertTrue(a["risk"]["loss_warning"])
        self.assertAlmostEqual(bot.risk_budget(a,CFG,660),25)
    def test_loss_guard_preserves_exit(self):
        a=bot.fresh()
        a["realized"]=-201
        bot.risk_update(a,600,None)
        self.assertTrue(a["risk"]["capital_blocked"])
        self.assertTrue(a["risk"]["loss_warning"])
        self.assertIsNotNone(bot.decision(a,100,"buy",600,600,CFG))
        bot.execute(a,100,("buy","fixture"),600,600,CFG)
        self.assertEqual(bot.decision(a,95,"wait",660,660,CFG)[0],"sell")
    def test_three_loss_cooldown(self):
        a=bot.fresh()
        a["learning_samples"]=[{"profit":-1,"closed":t} for t in (100,200,300)]
        bot.risk_update(a,600,None)
        self.assertTrue(a["risk"]["loss_warning"])
        self.assertFalse(a["risk"]["entry_blocked"])
        bot.risk_update(a,22000,None)
        self.assertFalse(a["risk"]["loss_warning"])
    def test_depth(self):
        self.assertAlmostEqual(lab.average([(100,1),(102,1)],2),101)
        self.assertIsNone(lab.average([(100,1)],2))
        self.assertIsNone(lab.average([(100,1)],0))
    def test_lab_isolation(self):
        a=bot.fresh(); a["coverage"]=3
        q={"bid":99.9,"ask":100.,"ts":600,"bids":[(99.9,100)],"asks":[(100.,100)]}
        lab.update(a,q,"buy",600,600,CFG)
        self.assertEqual(a["cash"],10000)
        self.assertEqual(a["btc"],0)
        p=a["lab"]["wallets"]["trend"]
        self.assertGreater(p["btc"],0)
        before=p["cash"]
        lab.update(a,q,"buy",600,600,CFG)
        self.assertEqual(p["cash"],before)
    def test_no_maker_fill_on_touch(self):
        a=bot.fresh(); a["coverage"]=3
        q={"bid":99.9,"ask":100.,"ts":600,"bids":[(99.9,100)],"asks":[(100.,100)]}
        lab.update(a,q,"buy",600,600,CFG)
        p=a["lab"]["wallets"]["maker"]
        self.assertIn("pending",p)
        q.update(bid=99.8,ask=99.9,ts=660,bids=[(99.8,100)],asks=[(99.9,100)])
        lab.update(a,q,"buy",660,660,CFG)
        self.assertEqual(p["btc"],0)
    def test_history_gap(self):
        rows=[[i*300000,100,0,0,100,0,(i+1)*300000-1] for i in range(600) if i!=300]
        with self.assertRaises(ValueError): ai.evaluate(rows,5,5,200000)
    def test_quote_rejects_stale(self):
        with patch.object(bot,"get",return_value={"metadata":{"timestamp":0,"region":"EEA"}}):
            with self.assertRaises(ValueError): bot.book_quote(0,100)
if __name__=="__main__": unittest.main()
